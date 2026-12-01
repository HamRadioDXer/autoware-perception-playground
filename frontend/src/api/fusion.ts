import {apiRequest,apiBlob,AUTH_TOKEN_KEY} from './http'
import type {ExperimentSession} from '@/types'
import type {FusionOverview,FusionParameters,FusionNode,FusionJob,PreparedFusionFrame,FusionFrame} from '@/types/fusion'
const base=(id:number)=>`/sessions/${id}/fusion`
export const fusionApi={
 overview:(id:number)=>apiRequest<FusionOverview>(base(id)),
 preset:(id:number)=>apiRequest<FusionOverview>(base(id)+'/preset',{method:'POST',body:{},timeoutMs:120000}),
 parameters:(id:number,revision:number,values:FusionParameters)=>apiRequest<FusionOverview>(base(id)+'/parameters',{method:'PUT',body:{revision,values}}),
 run:(id:number,body:{revision:number;kind:'FUSION_RUN'|'FUSION_ASSESS';node:FusionNode;mode:'clip'|'frame';baseline:boolean;frame_id?:string})=>apiRequest<FusionJob>(base(id)+'/runs',{method:'POST',body,timeoutMs:120000}),
 cancel:(id:number,job:string)=>apiRequest<FusionJob>(base(id)+`/jobs/${job}/cancel`,{method:'POST',body:{}}),
 index:(id:number,job:string)=>apiRequest<{frames:Array<{id:string;index:number}>}>(base(id)+`/jobs/${job}/frames`),
 frame:(id:number,job:string,frame:string,signal?:AbortSignal)=>apiBlob(base(id)+`/jobs/${job}/frames/${frame}`,{signal}),
 comparison:(id:number,body:{revision:number;node:FusionNode;run_a:string;run_b:string;frame_id:string;observation:string})=>apiRequest<FusionOverview>(base(id)+'/comparison',{method:'PUT',body,timeoutMs:120000}),
 log:(id:number,job:string)=>apiBlob(base(id)+`/jobs/${job}/log`),
 download:(id:number,run:string)=>apiBlob(base(id)+`/runs/${run}/download`),
 retry:(id:number)=>apiRequest<ExperimentSession>(base(id)+'/retry',{method:'POST',body:{}}),
}

export async function decodeFusionPacket(buffer:ArrayBuffer):Promise<PreparedFusionFrame>{
 const bytes=new Uint8Array(buffer),header=new DataView(buffer)
 if(buffer.byteLength<16||new TextDecoder().decode(bytes.subarray(0,4))!=='E08F')throw Error('同步帧格式无效')
 const metadataLength=header.getUint32(4,true),imageLength=header.getUint32(8,true),cloudLength=header.getUint32(12,true)
 if(16+metadataLength+imageLength+cloudLength!==buffer.byteLength||cloudLength%16!==0)throw Error('同步帧材料不完整')
 const frame=JSON.parse(new TextDecoder().decode(bytes.subarray(16,16+metadataLength))) as FusionFrame
 const imageStart=16+metadataLength,cloudStart=imageStart+imageLength
 const cloud=new Float32Array(buffer.slice(cloudStart)),url=URL.createObjectURL(new Blob([buffer.slice(imageStart,cloudStart)],{type:'image/jpeg'}))
 const image=new Image();image.src=url
 try{await image.decode();if(image.naturalWidth!==frame.width||image.naturalHeight!==frame.height)throw Error('图像与帧信息不一致')}
 catch(e){URL.revokeObjectURL(url);throw e}
 return{frame,image,url,cloud,dispose:()=>URL.revokeObjectURL(url)}
}

export class FusionStream{
 private socket:WebSocket|null=null
 private timer:ReturnType<typeof setTimeout>|null=null
 private stopped=false
 private generation=0
 constructor(private sid:number,private jid:string,private commit:(frame:PreparedFusionFrame)=>Promise<void>|void,private status:(job:FusionJob)=>void,private connection:(state:string)=>void,private finished:()=>void){}
 connect(){
  if(this.stopped)return
  const generation=++this.generation
  const origin=import.meta.env.VITE_WS_BASE_URL?.trim()||`${location.protocol==='https:'?'wss':'ws'}://${location.host}`
  const token=localStorage.getItem(AUTH_TOKEN_KEY)
  if(!token){this.connection('登录已过期');return}
  this.connection('正在连接实时结果')
  const socket=new WebSocket(`${origin}/ws/sessions/${this.sid}/fusion/jobs/${this.jid}`,['bearer',token]);socket.binaryType='arraybuffer';this.socket=socket
  socket.onopen=()=>this.connection('实时结果已连接')
  socket.onmessage=async event=>{
   try{
    if(typeof event.data==='string'){
     const value=JSON.parse(event.data)
     if(value.type==='status')this.status(value.job)
     if(value.type==='finished'){this.stopped=true;this.finished();this.connection('运行已结束')}
    }else{
     const prepared=await decodeFusionPacket(event.data)
     if(this.stopped||generation!==this.generation){prepared.dispose();return}
     await this.commit(prepared)
     if(socket.readyState===WebSocket.OPEN)socket.send(JSON.stringify({type:'ack',frame_id:prepared.frame.frame_id}))
    }
   }catch(e){this.connection(e instanceof Error?e.message:'同步帧读取失败');socket.close()}
  }
  socket.onerror=()=>socket.close()
  socket.onclose=event=>{if(this.stopped)return;if([4401,4403,4404].includes(event.code)){this.connection('无权连接，请重新登录或检查实验归属');return}this.connection('连接中断，正在恢复最新帧');this.timer=setTimeout(()=>this.connect(),1500)}
 }
 dispose(){this.stopped=true;this.generation++;if(this.timer)clearTimeout(this.timer);this.socket?.close();this.socket=null}
}
