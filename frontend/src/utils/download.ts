/** 二进制文件下载工具：走 axios blob 下载（自动带 X-Auth-Token），失败时解析后端 JSON 错误体的 msg 提示用户；用于 Excel 模板 / 导出文件 / 错误清单这类非 JSON 响应 */

import axios from 'axios'
import { ElMessage } from 'element-plus'
import { useUserStore } from '@/stores/user'

/** 从 blob 错误体里取后端返回的 msg（后端错误响应仍是 {status,msg} JSON） */
async function readErrorMessage(data: unknown): Promise<string> {
  if (!(data instanceof Blob)) {
    return ''
  }
  try {
    const text = await data.text()
    const parsed = JSON.parse(text)
    return parsed?.msg || ''
  } catch {
    return ''
  }
}

/**
 * 下载二进制文件并触发浏览器保存
 *
 * @param url 后端下载端点（相对路径即可）
 * @param filename 保存到本地的文件名
 * @returns 是否下载成功
 */
export async function downloadBlob(url: string, filename: string): Promise<boolean> {
  const token = useUserStore().token
  try {
    const res = await axios.get(url, {
      headers: token ? { 'X-Auth-Token': token } : {},
      responseType: 'blob',
    })
    const href = URL.createObjectURL(new Blob([res.data]))
    const link = document.createElement('a')
    link.href = href
    link.download = filename
    document.body.appendChild(link)
    link.click()
    document.body.removeChild(link)
    URL.revokeObjectURL(href)
    return true
  } catch (err: any) {
    const msg = await readErrorMessage(err?.response?.data)
    ElMessage.error(msg || '下载失败，请稍后重试')
    return false
  }
}
