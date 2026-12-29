<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import {
  ArrowLeft, CircleAlert, CircleHelp, ChevronDown, LoaderCircle,
  Smartphone, Trash2, X,
} from 'lucide-vue-next'
import { bytes,root,request } from './api'
import Home from './Home.vue'
import Review from './Review.vue'
import Compression from './Compression.vue'
import ToolIcon from './ToolIcon.vue'
import { tools } from './tools'
import { useTask } from './useTask'

const {
  kind,mode,ocrMode,unwarp,task,taskUrl,label,edits,dirty,busy,error,canRender,canRetry,page,revision,
  begin,compress,save,generate,reprocess,cleanup,retry,
} = useTask()
const current = computed(() => tools.find(tool=>tool.key===kind.value)!)
const home = computed(() => !task.value && !busy.value)
const hints = computed(() => Array.from(new Set([...(task.value?.warnings || []), ...(task.value?.pages?.[page.value]?.warnings || [])])))
const dialog = ref<HTMLDialogElement>()
const popup = ref<'qr'|'guide'|'remove'>('guide')
const qrFailed = ref(false)
const lan = ref<string|null>()
const notice = ref('')
const progress = computed(() => task.value?.status==='running' || task.value?.status==='queued' ? task.value.progress : 0)
let timer:number
function notify(text:string) {
  notice.value=text
  window.clearTimeout(timer)
  timer = window.setTimeout(()=>notice.value='',2800)
}
async function openWindow(type:typeof popup.value) {
  qrFailed.value=false
  popup.value=type
  dialog.value?.showModal()
  if(type === 'qr') {
    lan.value=undefined
    try {
      const service=await (await request('/health')).json()
      lan.value=service.lan || null
    } catch {
      qrFailed.value=true
    }
  }
}
function back() {
  if (home.value) return
  if (!task.value || (task.value.status==='failed' && !task.value.recoverable)) return cleanup()
  openWindow('remove')
}
watch(kind,() => {error.value=''})
watch(home,()=>window.scrollTo(0,0))
</script>

<template>
  <header class="topline">
    <div class="nav-shell">
      <button type="button" class="brand" @click="back" aria-label="ScanStar 首页"><img src="/mark.svg" width="37" height="37" alt="">ScanStar</button>
      <nav>
        <button class="text-button" type="button" @click="openWindow('guide')"><CircleHelp :size="17"/>使用指南</button>
        <button class="secondary qr" type="button" @click="openWindow('qr')"><Smartphone :size="16"/>手机访问</button>
      </nav>
    </div>
  </header>
  <Home v-if="home" v-model="kind" v-model:ocr-mode="ocrMode" v-model:unwarp="unwarp" :error="error" @select="begin"/>
  <main v-else class="workspace">
    <div class="file-summary">
      <button type="button" class="secondary icon" aria-label="返回首页" @click="back"><ArrowLeft/></button>
      <ToolIcon :kind="kind" :class="kind"/>
      <div><h1>{{current.name}}<template v-if="kind==='ocr'"> · {{ {fast:'快速',smart:'智能',accurate:'高精度'}[task?.ocr_mode || ocrMode] }}</template></h1>
        <small v-if="label" :title="label">{{label}}<template v-if="task"> · {{bytes(task.size)}}<template v-if="task.page_count"> · {{task.page_count}} 页</template></template></small>
      </div>
      <button v-if="!busy" type="button" class="text-button close-task" @click="back"><Trash2 :size="16"/>清理并返回</button>
    </div>
    <div v-if="busy" class="panel progress" role="status">
      <LoaderCircle class="spin" :size="39"/>
      <h2>{{progress || task?.status==='queued' ? task?.message || busy : busy}}</h2>
      <progress max="100" :value="progress || undefined"/>
      <small>{{progress ? Math.round(progress) + '%' : '请稍候'}}</small>
      <button type="button" v-if="busy!=='正在清理任务'" class="secondary" @click="back">取消任务</button>
    </div>
    <template v-else>
      <div v-if="error" class="error" role="alert"><CircleAlert :size="18"/>{{error}}
        <button v-if="canRetry" class="secondary" type="button" @click="retry">重试</button>
      </div>
      <template v-if="canRender && task">
        <p v-if="hints.length===1" class="warnings single"><CircleAlert :size="16"/>{{hints[0]}}</p>
        <details v-else-if="hints.length>1" class="warnings">
          <summary><CircleAlert :size="16"/>{{hints[0]}}<span>等 {{hints.length}} 条提示</span><ChevronDown :size="15"/></summary>
          <p v-for="line in hints.slice(1)" :key="line">{{line}}</p>
        </details>
        <Compression v-if="kind==='compress'" v-model:mode="mode" v-model:page="page" :task="task" :url="taskUrl" @compress="compress"/>
        <Review v-else v-model:edits="edits" v-model:page="page" :revision="revision" :task="task" :url="taskUrl"
                @generate="generate" @save="save" @reprocess="reprocess" @notice="notify"/>
        <footer v-if="task.status==='failed'" class="work-foot">已保留校对内容，可重新生成文件。</footer>
        <footer v-else class="work-foot">任务完成 · 耗时 {{Number(task.elapsed||0).toFixed(1)}} 秒 · 文件保留 1 小时，请及时下载</footer>
      </template>
      <div class="fallback" v-else><button class="primary" type="button" @click="cleanup">重新选择文件</button></div>
    </template>
  </main>
  <dialog ref="dialog" aria-labelledby="dialog-title" @click.self="dialog?.close()">
    <section>
      <button class="icon close-dialog" type="button" aria-label="关闭" @click="dialog?.close()"><X/></button>
      <template v-if="popup==='qr'">
        <h2 id="dialog-title">手机访问</h2>
        <p v-if="qrFailed" class="error">二维码加载失败，请检查网络并重试。</p>
        <p v-else-if="lan === undefined" role="status">正在检查局域网连接…</p>
        <p v-else-if="!lan" class="lan-disabled">当前未开启局域网访问。请将手机和电脑连接到同一 Wi-Fi 或热点，然后使用 局域网启动器（Mac 请双击 Start-ScanStar-LAN.command）开启手机访问。</p>
        <template v-else>
          <p>将手机和电脑连接到同一 Wi-Fi 或热点，使用手机浏览器扫码或输入下方地址。</p>
          <img :src="root+'/qr.png'" width="202" height="202" class="qrcode" alt="手机访问二维码" @error="qrFailed=true">
          <p class="lan-address">{{lan}}</p>
        </template>
        <small>两台设备的任务相互独立。请在可信网络中使用。</small>
      </template>
      <template v-else-if="popup==='guide'">
        <h2 id="dialog-title">使用指南</h2>
        <h3>PDF 转 Word</h3>
        <p>选择 PDF，转换完成后对照原稿并下载 Word。若修改了文字，需要重新生成文件。</p>
        <h3>PDF 压缩</h3>
        <p>选择压缩模式，可填写文件大小上限。若有两个版本，切换预览后下载当前版本。放大核对小字、表格和印章。</p>
        <h3>OCR 文字识别</h3>
        <p>支持中英文 PDF、JPG 或 PNG。选择原图中的文字区域进行修改，点击待校对提示跳转到低置信度文字。</p>
        <small>文件仅在当前服务处理，1 小时后清理。遇到受密码保护的文档，请先在本地解锁。</small>
      </template>
      <template v-else>
        <h2 id="dialog-title">{{busy?'取消任务？':'清理本次任务？'}}</h2>
        <p>{{dirty ? '还有未保存的校对内容。':''}}返回首页后会清理本次上传的文件和处理结果，已下载的文件不受影响。</p>
        <div class="dialog-actions">
          <button type="button" class="secondary" @click="dialog?.close()">继续{{busy?'等待':'查看'}}</button>
          <button type="button" class="primary" @click="dialog?.close();cleanup()">{{busy?'确认取消':'清理并返回'}}</button>
        </div>
      </template>
    </section>
  </dialog>
  <div v-if="notice" role="status" class="toast">{{notice}}</div>
</template>
