/** 通用 API 响应封装类型：后端统一返回 {status, msg, timestamp, data}（见 backend/extensions/views.py::BaseView） */

/** 统一响应封装 */
export interface ApiEnvelope<T> {
  /** 业务状态码（0 = 成功） */
  status: number
  /** 提示文案 */
  msg: string
  /** 服务端时间戳（epoch 秒） */
  timestamp?: number
  /** 业务数据 */
  data: T
}