import type {FusionFrame, FusionNode} from '@/types/fusion'

// Resolve through the native assignment, never through proximity on the screen.
export function resolveSelection(frame: FusionFrame | undefined, id: string | null, node: FusionNode) {
  if (!frame || !id) return null
  let track = frame.tracks.find(t => t.id === id)
  let image = frame.detections.find(d => d.id === id)
  let box = frame.boxes.find(b => b.id === (track?.source_object_id ?? id))
  const association = frame.associations.find(a => image ? a.detection_id === image.id : box && a.object_id === box.id)
  box ??= frame.boxes.find(b => b.id === association?.object_id)
  image ??= frame.detections.find(d => d.id === association?.detection_id)
  track ??= frame.tracks.find(t => t.source_object_id === box?.id)
  const cloudId = ['tracking', 'prediction'].includes(node) ? track?.id ?? null : box?.id ?? null
  return {track, image, box, association, cloudId,
    imageIds: [image?.id, box?.id, track?.id].filter((v): v is string => Boolean(v))}
}
