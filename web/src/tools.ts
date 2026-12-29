import type { Kind, Mode } from './api'

export const tools: {key: Kind, name: string, detail: string, short: string, formats: string}[] = [
  {key:'pdf-to-word', name:'PDF 转 Word', detail:'保留排版，生成可编辑文档', short:'转 Word', formats:'.pdf,application/pdf'},
  {key:'compress', name:'PDF 压缩', detail:'按需压缩，对照查看清晰度', short:'压缩 PDF', formats:'.pdf,application/pdf'},
  {key:'ocr', name:'OCR 文字识别', detail:'识别中英文，逐段对照校对', short:'文字识别', formats:'.pdf,.png,.jpg,.jpeg,application/pdf,image/png,image/jpeg'},
]
export const modes: {key: Mode, name: string, description: string}[] = [
  {key:'lossless',name:'无损',description:'优化文档结构，保留图像细节'},
  {key:'balanced',name:'均衡',description:'适度压缩图片，兼顾清晰度与大小'},
  {key:'strong',name:'强力',description:'尽量减小体积，图片细节可能减少'},
]
