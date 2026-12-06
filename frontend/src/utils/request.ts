/** axios 请求封装：X-Auth-Token header（与后端 @require_login 对齐，token 来自 useUserStore().token），后端响应 {status,msg,data}，dev 走 vite devServer.proxy 转发到 :8000；拦截器默认 toast 全部错误（errorMessageMode: 'none' 可关闭），错误文案以端 msg 为准 */

import axios, { type AxiosRequestConfig } from 'axios'
import { ElMessage } from 'element-plus'
import router from '@/router'
import { useUserStore } from '@/stores/user'
import { useAppStore, type SystemStatus } from '@/stores/app'

declare module 'axios' {
  export interface AxiosRequestConfig {
    /**
     * 错误提示模式
     * - 'message'（默认）：拦截器 toast；'none'：关闭默认 toast，调用方自行处理；'modal'：预留弹窗模式（暂未启用）
     */

    errorMessageMode?: 'message' | 'none' | 'modal'
  }
}

const service = axios.create({ timeout: 30000 })

// 自动注入 X-Auth-Token
service.interceptors.request.use(
  config => {
    const userStore = useUserStore()
    if (userStore.token) {
      const headers = config.headers as Record<string, string>
      headers['X-Auth-Token'] = userStore.token
    }
    return config
  },
  error => Promise.reject(error),
)

// 只放真正的认证错误码，混进业务码会被误判跳登录页
const UNAUTHORIZED_STATUS = [101001] // ERROR_USER_TOKEN_NOT_EXISTS
// msg 兜底正则：防 status 字段类型丢失时漏判
const UNAUTHORIZED_MSG_REGEX = /请重新登录|Authorization token is missing|Authorization token is invalid|登录已过期|登录.*失效|登录.*过期/
// 连接层错误特征：dev 代理转发失败时返回纯文本错误体，而非后端 JSON
const CONNECTION_ERROR_REGEX = /ECONNREFUSED|ECONNRESET|EHOSTUNREACH|ENETUNREACH|ENOTFOUND|socket hang up/i
// 网关错误码：由前置代理返回，代表后端不可达
const GATEWAY_ERROR_STATUS = [502, 503, 504]

/**
 * 更新系统状态指示器
 * - 状态未变化时不写入，避免每次请求都触发持久化
 * - pinia 尚未初始化时静默跳过
 */
function setAppStatus(status: SystemStatus): void {
  try {
    const appStore = useAppStore()
    if (appStore.status !== status) {
      appStore.setStatus(status)
    }
  } catch {
    /* pinia 还未初始化时跳过 */
  }
}

service.interceptors.response.use(
  response => {
    // token 滑动续期：后端在响应头 X-Token-Expires-At 返回最新过期时间（header 名被 axios 规范化为小写）
    const newExpiresAt = response.headers?.['x-token-expires-at']
    if (newExpiresAt) {
      try {
        const userStore = useUserStore()
        if (userStore.token_expires_at !== newExpiresAt) {
          userStore.token_expires_at = newExpiresAt
        }
      } catch {
        /* pinia 还未初始化时跳过 */
      }
    }
    // 请求已到达后端，恢复系统状态指示
    setAppStatus('normal')
    return response.data
  },
  error => {
    const data = error.response?.data
    const status = error.response?.status
    const isTimeout = error.code === 'ECONNABORTED'
    // 业务错误：后端返回结构化 {status,msg,data}
    const isBizError = !isTimeout && !!data && typeof data === 'object' && typeof data.msg === 'string'
    // 无响应体：axios 网络层失败，如目标端口拒连、连接重置
    const isNetworkError = !error.response && !!error.request
    // 响应体为纯文本：dev 代理转发失败时返回错误文本，而非后端 JSON
    const isRawTextBody = !!error.response && !isBizError && typeof data === 'string'
    // 代理转发失败：响应体带连接层错误特征
    const isProxyFailure = isRawTextBody && CONNECTION_ERROR_REGEX.test(data)
    // 网关错误：前置代理连不上后端
    const isGatewayError = !!status && GATEWAY_ERROR_STATUS.indexOf(status) !== -1
    // 后端不可达：无响应、代理转发失败、网关错误三者之一
    const isBackendDown = isNetworkError || isProxyFailure || isGatewayError

    const errorMessageMode = (error.config as AxiosRequestConfig | undefined)?.errorMessageMode ?? 'message'
    if (errorMessageMode !== 'none') {
      // 系统错误用固定友好文案；BizException 直接 toast 后端 msg
      const userMsg = isBizError
        ? data.msg
        : isTimeout
          ? '请求超时，请稍后重试'
          : isBackendDown
            ? '后端服务未连接，请确认后端服务已启动'
            : '服务异常，请稍后重试'
      ElMessage({ message: userMsg, type: 'error', duration: 3 * 1000 })
    }

    // 开发者调试：详细错误（toast 是用户视角，这里是开发者视角）
    console.error('[request] 调用失败:', error)

    // 联动 app store 状态指示器：后端不可达置停服，其余错误说明后端可达
    setAppStatus(isBackendDown ? 'down' : 'normal')

    // 未授权：清空 user store + 跳登录页（双轨：status 码 + msg 正则兜底）
    if (data) {
      const statusMatched = UNAUTHORIZED_STATUS.indexOf(data.status) !== -1
      const msgMatched = typeof data.msg === 'string' && UNAUTHORIZED_MSG_REGEX.test(data.msg)
      if (statusMatched || msgMatched) {
        const currentPath = window.location.pathname
        if (currentPath !== '/login') {
          useUserStore().clear()
          router.push({ path: '/login', query: { redirect: currentPath } })
        }
      }
    }

    // 标准化 err：调用方需要 err.responseData 拿原始数据（如表单内联展示）
    const normalizedError: any = error
    normalizedError.isTimeout = isTimeout
    normalizedError.isNetworkError = isNetworkError
    normalizedError.isBackendDown = isBackendDown
    normalizedError.isBizError = isBizError
    normalizedError.isSystemError = !isBizError
    normalizedError.responseData = data
    return Promise.reject(normalizedError)
  },
)

export default service