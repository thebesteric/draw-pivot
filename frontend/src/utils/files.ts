import type { Category } from '../types/workspace'

const documents = '.pdf,.txt,.md,.csv,.docx,.xlsx,.pptx'
const images = '.jpg,.jpeg,.png,.webp'
export const fileTypes: Record<Category, string> = {
  main_dwg: '.dwg',
  document: documents,
  render: images,
  supplement: [documents, images, '.dwg'].join(','),
}

/** 格式化文件大小，保留小文件的准确字节数。 */
export function fileSize(size: number) {
  if (size < 1024) return `${size} B`
  if (size < 1024 ** 2) return `${(size / 1024).toFixed(1)} KB`
  return `${(size / 1024 ** 2).toFixed(1)} MB`
}

/** 仅为允许的图片和小型文本创建内嵌预览，其他格式通过原件下载。 */
export function previewType(name: string, size: number) {
  const ext = name.split('.').at(-1)?.toLowerCase()
  if (ext && ['png', 'jpg', 'jpeg', 'webp'].includes(ext)) return 'image/' + (ext === 'jpg' ? 'jpeg' : ext)
  if (ext && ['txt', 'md', 'csv'].includes(ext) && size <= 1024 ** 2) return 'text/plain'
  return ''
}
