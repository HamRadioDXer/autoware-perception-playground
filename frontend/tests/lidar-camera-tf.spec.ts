import { describe,it,expect } from 'vitest'
import { cameraPoseInLidar } from '@/utils/lidarCameraTf'
describe('TF view uses the inverse extrinsic and correct optical/FLU axes',()=>{
  const transform=[[0,-1,0,.2],[0,0,-1,-.1],[1,0,0,.3],[0,0,0,1]]
  it('places the camera origin at -R transpose times t, rather than t',()=>{
    const result=cameraPoseInLidar(transform)
    for(const [i,value] of [-.3,.2,-.1].entries())expect(result.position[i]).toBeCloseTo(value)
    expect(result.rows[0]!.slice(0,3)).toEqual([0,0,1])
  })
  it('shows FLU camera axes as X forward, Y left, Z up',()=>{
    const result=cameraPoseInLidar(transform,false)
    for(let r=0;r<3;r++)for(let c=0;c<3;c++)expect(result.rows[r]![c]).toBeCloseTo(Number(r===c))
    result.rpy.forEach(value=>expect(value).toBeCloseTo(0))
  })
  it('rejects nonfinite or incomplete matrices',()=>{
    expect(()=>cameraPoseInLidar([[1]])).toThrow()
    expect(()=>cameraPoseInLidar(transform.map(row=>row.map(()=>NaN)))).toThrow()
  })
})
