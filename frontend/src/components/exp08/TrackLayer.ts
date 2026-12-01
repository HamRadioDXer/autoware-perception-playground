import * as THREE from 'three'
export interface TrackPath{id:string;center:number[];speed_mps:number;history:Array<{position:number[]}>;prediction:Array<{position:number[]}>}
export class TrackLayer{
 object=new THREE.Group()
 private objects=new Map<string,{past:THREE.Line;future:THREE.Line;label:THREE.Sprite;text:string}>()
 private line(points:number[][],line:THREE.Line){
  const values=new Float32Array(points.flat()),old=line.geometry.getAttribute('position')
  if(!old||old.array.length!==values.length){line.geometry.dispose();line.geometry=new THREE.BufferGeometry();line.geometry.setAttribute('position',new THREE.BufferAttribute(values,3))}
  else{(old.array as Float32Array).set(values);old.needsUpdate=true}
  line.geometry.computeBoundingSphere();line.computeLineDistances();line.visible=points.length>1
 }
 update(paths:TrackPath[],selected:string|null,showPrediction:boolean){
  const ids=new Set(paths.map(p=>p.id))
  for(const[id,item]of this.objects)if(!ids.has(id)){this.object.remove(item.past,item.future,item.label);this.free(item);this.objects.delete(id)}
  for(const path of paths){
   let item=this.objects.get(path.id)
   if(!item){item={past:new THREE.Line(new THREE.BufferGeometry(),new THREE.LineBasicMaterial({color:0x35d3b0})),future:new THREE.Line(new THREE.BufferGeometry(),new THREE.LineDashedMaterial({color:0xf8bb48,dashSize:.55,gapSize:.3})),label:new THREE.Sprite(new THREE.SpriteMaterial({depthTest:false})),text:''};this.objects.set(path.id,item);this.object.add(item.past,item.future,item.label)}
   this.line(path.history.map(p=>p.position),item.past);this.line(showPrediction?path.prediction.map(p=>p.position):[],item.future)
   const text=`${path.id}  ${path.speed_mps.toFixed(1)} m/s${selected===path.id?' ●':''}`
   if(text!==item.text){const canvas=document.createElement('canvas');canvas.width=256;canvas.height=48;const ctx=canvas.getContext('2d')!;ctx.fillStyle='#102233dd';ctx.fillRect(0,0,256,48);ctx.fillStyle=selected===path.id?'#ffffff':'#7ce8d0';ctx.font='24px sans-serif';ctx.fillText(text,8,32);const material=item.label.material as THREE.SpriteMaterial;material.map?.dispose();material.map=new THREE.CanvasTexture(canvas);material.needsUpdate=true;item.text=text}
   item.label.position.set(path.center[0]!,path.center[1]!,path.center[2]!+2);item.label.scale.set(5,1,1)
  }
 }
 private free(item:{past:THREE.Line;future:THREE.Line;label:THREE.Sprite}){for(const line of[item.past,item.future]){line.geometry.dispose();(line.material as THREE.Material).dispose()}const m=item.label.material as THREE.SpriteMaterial;m.map?.dispose();m.dispose()}
 dispose(){for(const item of this.objects.values())this.free(item);this.objects.clear();this.object.clear()}
}
