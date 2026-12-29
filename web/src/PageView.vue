<script setup lang="ts">
import { nextTick, onBeforeUnmount, ref, shallowRef, watch } from 'vue'
import { ChevronsLeftRight, LoaderCircle } from 'lucide-vue-next'
import type { PDFDocumentProxy, PDFDocumentLoadingTask, RenderTask } from 'pdfjs-dist'
import type { Page, Block } from './api'

const props = defineProps<{
  source: string, image?: boolean, compare?: string, wordCompare?: boolean,
  page: number, zoom: number, markedPage?: Page, selected?: string, alt: string
}>()
const emit = defineEmits<{select: [id:string], count:[pages:number]}>()
const left = ref<HTMLCanvasElement>()
const right = ref<HTMLCanvasElement>()
const frame = ref<HTMLDivElement>()
const busy = ref(true), failure = ref('')
const split = ref(50)
const documents = shallowRef<PDFDocumentProxy[]>([])
const loading: PDFDocumentLoadingTask[] = []
let painting: RenderTask[] = []
let sourceKey = 0, paintKey = 0
let fetcher: AbortController | undefined

function stop() {
  paintKey++
  painting.forEach(job => job.cancel())
  painting = []
}
function dispose(job: PDFDocumentLoadingTask) {
  // PDF.js can reject inside the worker if it receives Terminate while still
  // creating the document manager. Let initialization settle off-screen first.
  const destroy = () => {
    clearTimeout(deadline)
    if (!job.destroyed) void job.destroy().catch(() => {})
  }
  const deadline = window.setTimeout(destroy, 30000)
  void job.promise.then(destroy, destroy)
}
function release() {
  sourceKey++
  fetcher?.abort()
  stop()
  documents.value = []
  loading.splice(0).forEach(dispose)
}
onBeforeUnmount(release)
watch(() => [props.source, props.compare, props.image], async () => {
  release()
  const key = sourceKey
  failure.value = ''
  busy.value = true
  if (props.image && !props.compare) return
  try {
    const [pdf, worker] = await Promise.all([
      import('pdfjs-dist/legacy/build/pdf.mjs'),
      import('pdfjs-dist/legacy/build/pdf.worker.min.mjs?url'),
    ])
    if (key !== sourceKey) return
    pdf.GlobalWorkerOptions.workerSrc = worker.default
    // Stop in-flight reads before a replaced or cleared job removes its files.
    const controller = new AbortController()
    fetcher = controller
    const urls = props.compare ? (props.image ? [props.compare] : [props.source,props.compare]) : [props.source]
    const buffers = await Promise.all(urls.map(async url=>{
      const res = await fetch(url,{signal:controller.signal,cache:'no-store'})
      if (!res.ok) throw new Error('预览文件不可用')
      return new Uint8Array(await res.arrayBuffer())
    }))
    if (key !== sourceKey) return
    for (const data of buffers) {
      loading.push(pdf.getDocument({
        data, cMapUrl:'/pdfjs/cmaps/', cMapPacked:true, standardFontDataUrl:'/pdfjs/standard_fonts/',
        wasmUrl:'/pdfjs/wasm/', iccUrl:'/pdfjs/iccs/', isEvalSupported:false,
      }))
    }
    const docs = await Promise.all(loading.map(job => job.promise))
    if (key !== sourceKey) return
    emit('count', docs[0].numPages)
    documents.value = docs
  } catch {
    if (key === sourceKey) showError()
  }
}, { immediate: true })

function showError() {
  failure.value = '本页预览加载失败，请下载文件查看。'
  busy.value = false
}
watch([documents, () => props.page, () => props.zoom], async ([docs, page], previous) => {
  stop()
  const key = paintKey
  const host = frame.value
  if (!host || !docs.length) return
  busy.value = true
  failure.value = ''
  if (previous[1] !== page) host.scrollTo(0, 0)
  try {
    await nextTick()
    if (key !== paintKey) return
    await Promise.all(docs.map(async (doc, index) => {
      if (page >= doc.numPages) {
        if (key === paintKey) {failure.value = '转换结果没有对应页，请切换页码查看。'; busy.value = false}
        return
      }
      const content = await doc.getPage(page + 1)
      if (key !== paintKey) return
      const raw = content.getViewport({scale:1})
      const width = Math.max(768, (host.clientWidth - 32) * props.zoom * Math.min(devicePixelRatio, 2))
      const scale = Math.min(width / raw.width, Math.sqrt(8e6 / raw.width / raw.height), 5000 / Math.max(raw.height, raw.width))
      const viewport = content.getViewport({scale})
      const canvas = index || props.image ? right.value! : left.value!
      canvas.width = Math.max(1, Math.ceil(viewport.width))
      canvas.height = Math.max(1, Math.ceil(viewport.height))
      const job = content.render({canvas, viewport})
      painting.push(job)
      await job.promise
      content.cleanup()
    }))
    if (key === paintKey) busy.value = false
  } catch {
    if (key === paintKey) showError()
  }
}, {flush:'post'})

function box(block: Block) {
  const {width, height} = props.markedPage!
  const [a,b,c,d] = block.bbox
  return {left:a/width*100+'%', top:b/height*100+'%', width:(c-a)/width*100+'%', height:(d-b)/height*100+'%'}
}
function reveal() {
  const host = frame.value
  const item = host?.querySelector<HTMLElement>('.mark.current')
  if (!host || !item) return
  const center = item.getBoundingClientRect(), view = host.getBoundingClientRect()
  if (center.top < view.top || center.bottom > view.bottom || center.left < view.left || center.right > view.right) {
    host.scrollBy({top:center.top-view.top-view.height/2+Math.min(center.height,view.height)/2,
      left:center.left-view.left-view.width/2+Math.min(center.width,view.width)/2,behavior:'smooth'})
  }
}
watch([() => props.selected, busy], () => { if (!busy.value && props.selected) reveal() }, {flush:'post'})
</script>

<template>
  <div ref="frame" class="viewer" :aria-label="alt" :aria-busy="busy">
    <div v-if="busy" class="frame-notice"><LoaderCircle class="spin" :size="20"/> 正在渲染</div>
    <div v-else-if="failure" class="frame-notice">{{failure}}</div>
    <div class="sheet" :class="{hidden: busy || failure}" :style="{width:(zoom * 100)+'%'}">
      <img v-if="image" :src="source" :alt="alt" @load="!compare && (busy=false)" @error="showError">
      <canvas v-else ref="left" :aria-label="alt"/>
      <template v-if="compare">
        <canvas ref="right" class="after" :style="{clipPath:'inset(0 0 0 '+split+'%)'}" :aria-label="wordCompare?'Word 预览':'压缩后'"/>
        <span class="split-handle" :style="{left:split+'%'}"><ChevronsLeftRight :size="22"/></span>
        <input class="split-control" :aria-label="wordCompare?'左右滑动比较原稿和 Word 预览':'左右滑动比较原稿和压缩结果'" type="range" min="0" max="100" v-model.number="split">
      </template>
      <template v-if="markedPage">
        <button v-for="block in markedPage.blocks.filter(b => b.type !== 'image' && (b.text || b.edited))"
                :key="block.id" class="mark" type="button" :aria-label="'校对 ' + (block.text.slice(0,35) || '空白区域')"
                :class="{current:selected===block.id, suspect:!block.edited && block.confidence<.9}"
                :style="box(block)" @click="emit('select', block.id)"/>
      </template>
    </div>
  </div>
</template>
