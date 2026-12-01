import sm

import numpy as np
import sys
import multiprocessing
import threading
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
import time
import copy
import cv2

# Bounded pending work depth (limits RAM; one worker pool for the whole dataset)
_QUEUE_DEPTH = 16
# Warn when extracting this many frames without --bag-freq (see kalibr_calibrate_cameras)
_WARN_IMAGES_WITHOUT_BAG_FREQ = 400
# Warn if no detections after this many frames
_WARN_ZERO_DETECTIONS_FRAMES = 32
_THREAD_LOCAL = threading.local()


def _format_eta(seconds):
    if seconds < 0:
        seconds = 0
    m, s = divmod(int(seconds), 60)
    h, m = divmod(m, 60)
    parts = []
    if h > 0:
        parts.append("{0}h".format(h))
    if m > 0:
        parts.append("{0}m".format(m))
    if s > 0 or not parts:
        parts.append("{0}s".format(s))
    return " ".join(parts)


class CornerExtractionProgress(object):
    """Per-frame progress with detection success count."""

    def __init__(self, total):
        self.total = total
        self.done = 0
        self.successes = 0
        self._start = None

    def sample(self, steps=1, successes=0):
        if self._start is None:
            self._start = time.time()
        self.done += steps
        self.successes += successes
        elapsed = time.time() - self._start
        if self.done > 0:
            per_frame = elapsed / self.done
            remaining = per_frame * max(0, self.total - self.done)
            rate = 100.0 * self.successes / self.done
            print(
                "\r  Progress {0}/{1}  |  {2} detections ok ({3:.0f}%)  |  ETA {4}                 ".format(
                    self.done,
                    self.total,
                    self.successes,
                    rate,
                    _format_eta(remaining),
                ),
                end=" ",
            )
            sys.stdout.flush()


def _thread_detector(base_detector):
    detectors = getattr(_THREAD_LOCAL, "detectors", None)
    if detectors is None:
        detectors = {}
        _THREAD_LOCAL.detectors = detectors

    key = id(base_detector)
    detector = detectors.get(key)
    if detector is None:
        detector = copy.copy(base_detector)
        detectors[key] = detector
    return detector


def _thread_extraction_worker(
    base_detector, idx, stamp, image, clearImages, noTransformation
):
    detector = _thread_detector(base_detector)
    if noTransformation:
        success, obs = detector.findTargetNoTransformation(stamp, np.array(image))
    else:
        success, obs = detector.findTarget(stamp, np.array(image))
    if clearImages and obs is not None:
        obs.clearImage()
    return success, obs, idx


def _sample_progress(iProgress, success):
    iProgress.sample(1, successes=1 if success == 1 else 0)
    if (
        iProgress.done == _WARN_ZERO_DETECTIONS_FRAMES
        and iProgress.successes == 0
    ):
        sm.logWarn(
            "No calibration target detected in the first {0} frames. "
            "Check --target yaml, topic, and that the bag shows the board.".format(
                _WARN_ZERO_DETECTIONS_FRAMES
            )
        )


def _extract_single_threaded(dataset, detector, clearImages, noTransformation, iProgress):
    targetObservations = []
    for timestamp, image in dataset.readDataset():
        if noTransformation:
            success, observation = detector.findTargetNoTransformation(timestamp, np.array(image))
        else:
            success, observation = detector.findTarget(timestamp, np.array(image))
        if clearImages and observation is not None:
            observation.clearImage()
        if success == 1:
            targetObservations.append(observation)
        _sample_progress(iProgress, success)
    return targetObservations


def _extract_threaded(
    dataset, detector, numThreads, clearImages, noTransformation, iProgress
):
    max_pending = max(_QUEUE_DEPTH, numThreads * 2)
    results = []
    dataset_iter = enumerate(dataset.readDataset())
    exhausted = False

    def submit_until_full(executor, pending):
        nonlocal exhausted
        while not exhausted and len(pending) < max_pending:
            try:
                idx, (timestamp, image) = next(dataset_iter)
            except StopIteration:
                exhausted = True
                break
            pending.add(
                executor.submit(
                    _thread_extraction_worker,
                    detector,
                    idx,
                    timestamp,
                    image,
                    clearImages,
                    noTransformation,
                )
            )

    pending = set()
    with ThreadPoolExecutor(max_workers=numThreads) as executor:
        submit_until_full(executor, pending)
        while pending:
            done, pending = wait(pending, return_when=FIRST_COMPLETED)
            for future in done:
                success, obs, frame_idx = future.result()
                if success:
                    results.append((obs, frame_idx))
                _sample_progress(iProgress, success)
            submit_until_full(executor, pending)

    results.sort(key=lambda tup: tup[1])
    return [obs for obs, _idx in results]


def extractCornersFromDataset(
    dataset,
    detector,
    multithreading=False,
    numProcesses=None,
    clearImages=True,
    noTransformation=False,
):
    print("Extracting calibration target corners")
    sys.stdout.flush()
    targetObservations = []
    numImages = dataset.numImages()

    iProgress = CornerExtractionProgress(numImages)

    if numImages >= _WARN_IMAGES_WITHOUT_BAG_FREQ and not multithreading:
        sm.logWarn(
            "Extracting corners from {0} images (single-threaded). "
            "Typical speed ~0.2–1 s/frame → about {1}–{2} min. "
            "Let it finish, or cancel and re-run with --bag-freq 5.0 to subsample.".format(
                numImages,
                max(1, int(numImages * 0.2 / 60)),
                max(1, int(numImages * 1.0 / 60)),
            )
        )

    if multithreading:
        if not numProcesses:
            numProcesses = max(1, multiprocessing.cpu_count() - 1)
        sm.logInfo(
            "Threaded corner extraction: {0} workers (C++ detector, no fork)".format(numProcesses)
        )
        try:
            targetObservations = _extract_threaded(
                dataset, detector, numProcesses, clearImages, noTransformation, iProgress
            )
        except Exception as e:
            sm.logWarn(
                "Threaded corner extraction failed ({0}). "
                "Retrying single-threaded.".format(e)
            )
            iProgress = CornerExtractionProgress(numImages)
            targetObservations = _extract_single_threaded(
                dataset, detector, clearImages, noTransformation, iProgress
            )
    else:
        sm.logInfo("Single-threaded corner extraction")
        targetObservations = _extract_single_threaded(
            dataset, detector, clearImages, noTransformation, iProgress
        )

    if len(targetObservations) == 0:
        print("\r")
        sm.logFatal(
            "No corners could be extracted for camera {0}! "
            "Check the calibration target configuration and dataset.".format(dataset.topic)
        )
    else:
        print(
            "\r  Extracted corners for %d images (of %d images)                              "
            % (len(targetObservations), numImages)
        )

    cv2.destroyAllWindows()
    return targetObservations
