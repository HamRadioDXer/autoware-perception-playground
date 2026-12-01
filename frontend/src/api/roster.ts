import { apiRequest, apiBlob } from './http'
import type { AcademicTerm,TeachingClass,RosterStudent,ImportBatch,Enrollment } from '@/types/roster'
export const rosterApi={
 terms:()=>apiRequest<AcademicTerm[]>('/teacher/terms'),
 classes:(term_id?:number)=>apiRequest<TeachingClass[]>('/teacher/teaching-classes',{query:{term_id}}),
 createTerm:(body:{code:string;name:string;is_current:boolean})=>apiRequest<AcademicTerm>('/admin/terms',{method:'POST',body}),
 activate:(id:number)=>apiRequest(`/admin/terms/${id}/activate`,{method:'POST'}),
 createClass:(body:{term_id:number;code:string;name:string})=>apiRequest<TeachingClass>('/admin/teaching-classes',{method:'POST',body}),
 archive:(id:number,archived:boolean)=>apiRequest(`/admin/teaching-classes/${id}`,{method:'PATCH',body:{archived}}),
 students:(query:Record<string,string|number|boolean|undefined>)=>apiRequest<{total:number;items:RosterStudent[]}>('/teacher/students',{query}),
 createStudent:(body:{student_no:string;name:string;administrative_class:string;teaching_class_id:number})=>apiRequest<ImportBatch>('/admin/students',{method:'POST',body}),
 edit:(id:number,body:{name:string;administrative_class:string})=>apiRequest(`/admin/students/${id}`,{method:'PATCH',body}),
 state:(id:number,enabled:boolean,reason:string)=>apiRequest(`/admin/students/${id}/state`,{method:'POST',body:{enabled,reason}}),
 reset:(id:number,reason:string)=>apiRequest<{credential_export_id:string}>(`/admin/students/${id}/reset-password`,{method:'POST',body:{reason}}),
 transfer:(id:number,teaching_class_id:number,reason:string)=>apiRequest(`/admin/students/${id}/transfer`,{method:'POST',body:{teaching_class_id,reason}}),
 imports:(page=1)=>apiRequest<{total:number;items:ImportBatch[]}>('/admin/student-imports',{query:{page,page_size:30}}),
 batch:(id:string)=>apiRequest<ImportBatch>(`/admin/student-imports/${id}`),
 upload:(body:FormData)=>apiRequest<ImportBatch>('/admin/student-imports',{method:'POST',body,timeoutMs:60000}),
 confirm:(b:ImportBatch)=>apiRequest<ImportBatch>(`/admin/student-imports/${b.id}/confirm`,{method:'POST',body:{fingerprint:b.fingerprint}}),
 recheck:(id:string)=>apiRequest<ImportBatch>(`/admin/student-imports/${id}/recheck`,{method:'POST'}),
 template:(multiple:boolean)=>apiBlob('/admin/student-imports/template',{query:{multiple}}),
 errors:(id:string)=>apiBlob(`/admin/student-imports/${id}/errors`),
 credentials:(id:string)=>apiBlob(`/admin/credential-exports/${id}`),
 mine:()=>apiRequest<{managed:boolean;items:Enrollment[]}>('/students/me/enrollments'),
}
export function saveDownload(blob:Blob,name:string){
 const url=URL.createObjectURL(blob);const a=document.createElement('a');a.href=url;a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(url),1000)
}
