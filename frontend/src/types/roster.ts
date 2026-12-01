export interface AcademicTerm { id:number; code:string; name:string; is_current:boolean }
export interface TeachingClass { id:number; term_id:number; term_name:string; code:string; name:string; count:number; archived:boolean }
export interface TeachingContext { enrollment_id:number; teaching_class_id:number; class_code:string; class_name:string; term_id:number; term_code:string; term_name:string }
export interface Enrollment extends TeachingContext { active:boolean; archived:boolean; is_current:boolean }
export interface RosterStudent { id:number; user_id:number; student_no:string; username:string; name:string; administrative_class:string|null; enabled:boolean; must_change_password:boolean; enrollments:Enrollment[] }
export interface ImportRow { line:number; student_no:string; name:string; class_code:string; class_name:string; action:string; errors:string[]; warnings:string[] }
export interface ImportBatch { id:string; term_id:number; teaching_class_id:number|null; filename:string; source_hash:string; status:string; error:string|null; summary:Record<string,number>; warnings:string[]; new_classes:{code:string;name:string}[]; fingerprint:string; created_by:number; created_at:string; completed_at:string|null; credential_export_id:string|null; rows?:ImportRow[] }
export const importState:Record<string,string>={PREVIEW:'待确认',QUEUED:'等待导入',RUNNING:'正在创建账号',SUCCEEDED:'导入成功',FAILED:'导入失败',INTERRUPTED:'导入中断'}
export const rowState:Record<string,string>={CREATE:'新建账号并入班',ENROLL:'原账号加入教学班',SKIP:'已在班内，跳过',DUPLICATE:'重复行，跳过',ERROR:'需要修正'}
