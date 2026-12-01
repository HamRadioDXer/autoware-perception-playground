import { apiRequest } from '@/api/http'
import type { LoginRequest, LoginResponse, User } from '@/types'

export const authApi = {
  changePassword(current_password:string,new_password:string):Promise<LoginResponse>{
    return apiRequest<LoginResponse>('/auth/change-password',{method:'POST',body:{current_password,new_password}})
  },
  login(payload: LoginRequest): Promise<LoginResponse> {
    return apiRequest<LoginResponse>('/auth/login', {
      method: 'POST',
      body: payload,
      auth: false,
    })
  },

  me(): Promise<User> {
    return apiRequest<User>('/auth/me')
  },
}
