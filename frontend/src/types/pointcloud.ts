import type { ParameterSpec,PerceptionJob,PerceptionDataset,PointBox,PointFrame } from './perception'
import type { SessionStatus } from './index'
export type Exercise='crop'|'downsample'|'statistical'|'ray'|'cluster'|'pipeline'|'radius'|'ransac'
export type CloudParameters=Record<string,Record<string,number|boolean>|string>
export interface CloudExercise {id:Exercise;name:string;description:string;required:boolean;process_weight:number;quality_weight:number}
export interface CloudStats {raw_points:number;output_points:number;object_count:number;duration_ms:number;stage_ms:Record<string,number>;layer_points:Record<string,number>}
export interface CloudObjects {objects:PointBox[];plane:{normal:number[];center:number[];offset:number}|null;statistics:CloudStats|null;layers:string[]}
export interface CloudRun {id:string;dataset_id:string;kind:string;evidence_id:number;created_at:string;snapshot:{exercise:Exercise;scope:string;parameters:CloudParameters;parameter_digest:string;frame_ids:string[];frame_statistics:Record<string,CloudStats>;quality:Record<string,number>;runtime:Record<string,unknown>}}
export interface CloudScore {total:number;max_score:number;items:{id:string;name:string;score:number;max_score:number;reason:string;evidence_ids:number[];value?:Record<string,number>;threshold?:Record<string,number>}[]}
export interface PointCloudOverview {
 session_id:number;session_status:SessionStatus;course:{weights?:{data:number;process:number;quality:number;questions:number};version:string;exercises:CloudExercise[];parameters:Record<string,Record<string,ParameterSpec>>;steps:{code:string;name:string}[];practice_frame_limit:number;answers:{id:string;prompt:string;kind:string;required:boolean;options?:{id:string;label:string}[]}[];release:unknown};
 parameters:{dataset_id:string;exercises:Record<Exercise,CloudParameters>}|null;
 datasets:PerceptionDataset[];runs:CloudRun[];jobs:PerceptionJob[];capabilities:{worker_online:boolean;preset_ready:boolean;message:string};comparisons:{items:Partial<Record<Exercise,{run_a:string;run_b:string;note:string;frame_ids:string[]}>>};exercise_progress?:Record<Exercise,{baseline:boolean;variant:boolean;comparison:boolean;assessment:boolean;completed_count:number;total:number;completed:boolean}>;score:CloudScore;acceptance:{completed:boolean;passed:boolean;reasons:string[]};steps:{code:string;status:string}[]
}
export type {PointFrame}
