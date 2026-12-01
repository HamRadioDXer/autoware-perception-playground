import type {VisionBox} from '@/types/vision'
export const clamp = (value:number, low=0, high=1) => Math.min(high, Math.max(low,value))
export function normalizeBox(box:VisionBox):VisionBox {return {...box,x1:clamp(Math.min(box.x1,box.x2)),y1:clamp(Math.min(box.y1,box.y2)),x2:clamp(Math.max(box.x1,box.x2)),y2:clamp(Math.max(box.y1,box.y2))}}
export function moveBox(box:VisionBox,dx:number,dy:number):VisionBox {const x=clamp(dx,-box.x1,1-box.x2),y=clamp(dy,-box.y1,1-box.y2);return {...box,x1:box.x1+x,x2:box.x2+x,y1:box.y1+y,y2:box.y2+y}}
export function imagePoint(clientX:number,clientY:number,rect:{left:number;top:number;width:number;height:number},width:number,height:number,zoom=1,pan={x:0,y:0}) {const scale=Math.min(rect.width/width,rect.height/height);return {x:clamp(((clientX-rect.left-(rect.width-width*scale)/2)/scale-pan.x)/zoom/width),y:clamp(((clientY-rect.top-(rect.height-height*scale)/2)/scale-pan.y)/zoom/height)}}
export const boxColors=['#40d3b8','#ffa94d','#7da6ff','#ff7db7','#d1b4ff','#e4d956','#5dd8f5','#ff857b']
