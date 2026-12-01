#!/usr/bin/env python3
"""Admin-only publication gate using an actual complete 200-frame run."""
import argparse
import copy
import json
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"backend"))
from app.config import get_settings,load_yaml
from app.calibration_runtime import sha256_file,verify_hashes,write_json
from app.fusion_course import defaults,runtime_files
from app.fusion_metrics import evaluate,quality_ratios,validate_reference


def main():
    parser=argparse.ArgumentParser();parser.add_argument("--run",type=Path,required=True);args=parser.parse_args()
    settings=get_settings();root=settings.data_root/"perception/fusion/preset"
    course=load_yaml(settings.rule_file("EXP08"));manifest=json.loads((root/"manifest.json").read_text())
    request=json.loads((args.run/"request.json").read_text());response=json.loads((args.run/"result.json").read_text())
    if not response.get("ok"): raise ValueError("参考运行未成功")
    run=response["result"];verify_hashes(run["file_hashes"])
    if run["identity"]["runtime_sha256"] != sha256_file(Path(__file__).resolve().parents[1]/"backend/app/fusion_runtime.py"):
        raise ValueError("参考运行代码已变化，请重新实际运行")
    frames=[f for f in manifest["frames"] if f["split"]=="evaluation"]
    if len(frames)!=200 or [f["id"] for f in frames]!=run["frame_ids"] or run["parameters"]!=defaults(course): raise ValueError("参考输入必须是固定完整验收片段和默认参数")
    outputs=[json.loads(Path(x["path"]).read_text()) for x in run["frames"]];truth=json.loads(Path(manifest["truth_path"]).read_text())
    metrics=evaluate(frames,outputs,truth)
    if not validate_reference(metrics): raise ValueError("参考指标无效或移动轨迹/预测起点不足，拒绝发布")
    checks={}
    for name,target in (("empty","detection_quality"),("shuffled_ids","tracking_quality"),("static_prediction","prediction_quality"),("wrong_association","tracking_quality")):
        altered=copy.deepcopy(outputs)
        for index,r in enumerate(altered):
            if name=="empty":
                for key in ("detections","boxes","fused","tracks","tracks_world"):r[key]=[]
            elif name=="shuffled_ids":
                for key in ("tracks","tracks_world"):
                    for t in r[key]:t["id"]=f"{index}-{t['id']}"
            elif name=="static_prediction":
                for t in r["tracks_world"]:
                    for p in t["prediction"]:p["position"]=t["center"][:]
            else:
                for t in r["tracks"]:t["center"][0]+=20
        ratios=quality_ratios(evaluate(frames,altered,truth),metrics)
        checks[name]={"ratios":ratios,"rejected":ratios[target]<course["reference_fraction"]}
    if not all(c["rejected"] for c in checks.values()): raise ValueError("参考不能区分反例，拒绝发布")
    release={"course_version":course["version"],"manifest_sha256":sha256_file(root/"manifest.json"),"metrics":{k:v for k,v in metrics.items() if k!="frames"},
        "model_hashes":request["model_hashes"],"yolo_sha256":request["yolo_sha256"],"reference_run":str(args.run.resolve()),"reference_result_sha256":sha256_file(args.run/"result.json"),
        "runtime_identity":run["identity"],"counterexamples_passed":True,"counterexamples":checks,"runtime_files":runtime_files(settings)}
    write_json(root/"release.json",release)
    print(json.dumps({k:v for k,v in release.items() if k!="runtime_files"},ensure_ascii=False,indent=2))


if __name__=="__main__":main()
