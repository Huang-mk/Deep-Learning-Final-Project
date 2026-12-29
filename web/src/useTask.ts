import { computed, onBeforeUnmount, onMounted, ref, shallowRef } from 'vue'
import type { OcrMode } from './api'
import { errorText, poll, remove, request, root, send, urlFor, type Format, type Kind, type Mode, type Task } from './api'

const sessionKey = 'scanstar-active-task'
const delay = (ms:number) => new Promise(resolve => setTimeout(resolve, ms))
type Pending = (signal: AbortSignal) => Promise<Task>

export function useTask() {
  const kind = ref<Kind>('pdf-to-word')
  const mode = ref<Mode>('balanced')
  const ocrMode = ref<OcrMode>('smart')
  const targetBytes = ref<number>()
  const unwarp = ref(false)
  const task = shallowRef<Task>()
  const edits = ref<Record<string,string>>({})
  const dirty = computed(() => Object.keys(edits.value).length > 0)
  const busy = ref('')
  const error = ref('')
  const sourceFile = shallowRef<File>()
  const revision = ref(0)
  const page = ref(0)
  const label = computed(() => task.value?.filename || sourceFile.value?.name || '')
  const taskUrl = computed(() => task.value ? root + urlFor(task.value.id) : '')
  const canRender = computed(() => task.value?.status === 'done' || !!task.value?.recoverable)
  let running: AbortController | undefined
  let retryAction: (() => void) | undefined
  const canRetry = ref(false)

  function store(current?: Task) {
    task.value = current
    try {
      if (current) sessionStorage.setItem(sessionKey, JSON.stringify({id: current.id, kind:kind.value, mode:mode.value}))
      else sessionStorage.removeItem(sessionKey)
    } catch { /* Restricted browser storage only disables refresh recovery. */ }
  }

  async function execute(title:string, start: Pending, after?: (job:Task) => void) {
    if (busy.value) return
    const controller = new AbortController()
    running = controller
    const {signal} = controller
    busy.value = title
    error.value = ''
    canRetry.value = false
    let pending: Task | undefined
    try {
      pending = await start(signal)
      if (signal.aborted) return
      store(pending)
      let interrupted = 0
      while (pending.status === 'queued' || pending.status === 'running') {
        await delay(660 + interrupted * 800)
        if (signal.aborted) return
        try {
          pending = await poll(pending.id, signal)
          if (signal.aborted) return
          store(pending)
          interrupted = 0
        } catch (e) {
          if (e instanceof TypeError && ++interrupted <= 3) continue
          throw e
        }
      }
      if (pending.status !== 'done') {
        error.value = pending.error || pending.message || '任务失败，请重试。'
      } else {
        revision.value++
        after?.(pending)
      }
    } catch (e) {
      if (signal.aborted) return
      error.value = errorText(e)
      if (e instanceof TypeError) {
        const active = pending?.id
        canRetry.value = true
        retryAction = () => execute(title, active ? s => poll(active, s) : start, after)
      }
    } finally {
      if (running === controller) {
        running = undefined
        busy.value = ''
      }
    }
  }

  async function cleanup() {
    running?.abort()
    running = undefined
    const id = task.value?.id
    busy.value = '正在清理任务'
    error.value = ''
    try { if (id) await remove(id) }
    catch { error.value = '暂时无法清理远端文件，到期后服务将自动删除。' }
    store()
    sourceFile.value = undefined
    page.value = 0
    mode.value = 'balanced'
    ocrMode.value = 'smart'
    targetBytes.value = undefined
    unwarp.value = false
    edits.value = {}
    busy.value = ''
    canRetry.value = false
    retryAction = undefined
  }

  function upload(file:File, signal:AbortSignal, analyze=false) {
    sourceFile.value = file
    const form = new FormData()
    form.append('file', file)
    if (!analyze && kind.value === 'compress') form.append('mode', mode.value)
    if (!analyze && kind.value === 'compress' && targetBytes.value) form.append('target_bytes',String(targetBytes.value))
    if (kind.value === 'ocr') form.append('ocr_mode',ocrMode.value)
    if (kind.value === 'ocr' && unwarp.value) form.append('unwarp', 'true')
    return send('/'+(analyze ? 'analyze' : kind.value), form, signal)
  }

  function begin(file: File) {
    if (!file.size || file.size > 100 * 1024 * 1024) {
      error.value = '文件大小须在 0 到 100 MB 之间。'
      return
    }
    const allowed = kind.value === 'ocr' ? /\.(pdf|jpe?g|png)$/i : /\.pdf$/i
    if (!allowed.test(file.name)) {
      error.value = kind.value === 'ocr' ? '请选择 PDF、JPG 或 PNG 文件。' : '当前工具仅支持 PDF，可切换至 OCR 识别图片。'
      return
    }
    return execute('正在上传文件', signal => upload(file, signal, kind.value === 'compress'))
  }

  function compress(bytes?:number) {
    targetBytes.value = bytes
    const previous = task.value!
    return execute('正在准备压缩', async signal => {
      const file = sourceFile.value ?? new File(
        [await (await request(urlFor(previous.id, '/source'),{signal})).blob()],
        previous.filename, {type:'application/pdf'})
      const next = await upload(file, signal)
      if (previous.id !== next.id) void remove(previous.id).catch(() => {})
      return next
    })
  }

  async function saveEdits(signal:AbortSignal) {
    if (dirty.value) {
      const result = await send(urlFor(task.value!.id, '/content'), {edits:edits.value}, signal, 'PATCH')
      if (signal.aborted) return result
      store(result)
      edits.value = {}
    }
    return task.value!
  }

  const save = () => execute('正在保存校对', saveEdits)
  const reprocess = (rotation:number) => execute('正在重新识别本页', async signal => {
    const updated = await saveEdits(signal)
    return send(urlFor(updated.id,'/reprocess'), {page:page.value, rotation}, signal)
  })
  const generate = (format:Format) => execute('正在生成 '+format.toUpperCase(), async signal => {
    const updated = await saveEdits(signal)
    return send(urlFor(updated.id,'/export'), {format}, signal)
  })

  function beforeLeave(e:BeforeUnloadEvent) {
    if (!dirty.value) return
    e.preventDefault()
    e.returnValue = true
  }
  onMounted(() => {
    window.addEventListener('beforeunload', beforeLeave)
    try {
      const saved = JSON.parse(sessionStorage.getItem(sessionKey) || 'null')
      if (saved?.id && ['pdf-to-word','compress','ocr'].includes(saved.kind)) {
        kind.value = saved.kind
        mode.value = saved.mode
        void execute('正在恢复任务', signal => poll(saved.id, signal)).then(() => {
          if (!task.value) store()
          else ocrMode.value=task.value.ocr_mode || 'smart'
        })
      }
    } catch { /* Start from the home page. */ }
  })
  onBeforeUnmount(() => {
    window.removeEventListener('beforeunload', beforeLeave)
    running?.abort()
  })

  return {kind,mode,ocrMode,unwarp,task,taskUrl,label,edits,dirty,busy,error,canRender,canRetry,page,revision,
    begin,compress,save,generate,reprocess,cleanup,retry:() => retryAction?.()}
}
