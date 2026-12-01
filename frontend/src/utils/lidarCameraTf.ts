import { Euler, Matrix4, Quaternion, Vector3 } from 'three'

export function cameraPoseInLidar(transform:number[][], optical=true) {
  if(transform.length!==4||transform.some(row=>row.length!==4||row.some(n=>!Number.isFinite(n))))throw new Error('外参矩阵无效')
  const matrix=new Matrix4().set(...transform.flat() as [number,number,number,number,number,number,number,number,number,number,number,number,number,number,number,number]).invert()
  if(!optical)matrix.multiply(new Matrix4().set(0,-1,0,0, 0,0,-1,0, 1,0,0,0, 0,0,0,1))
  const position=new Vector3().setFromMatrixPosition(matrix),rotation=new Euler().setFromRotationMatrix(matrix,'ZYX'),quaternion=new Quaternion().setFromRotationMatrix(matrix)
  const rows=Array.from({length:4},(_,r)=>Array.from({length:4},(_,c)=>matrix.elements[c*4+r]!))
  return {matrix,rows,position:position.toArray(),rpy:[rotation.x,rotation.y,rotation.z].map(v=>v*180/Math.PI),quaternion:quaternion.toArray()}
}
