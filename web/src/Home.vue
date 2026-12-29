<script setup lang="ts">
import { computed, ref } from 'vue'
import { ArrowUpFromLine, BadgeCheck, Check, ShieldCheck, CircleAlert } from 'lucide-vue-next'
import type { Kind, OcrMode } from './api'
import { tools } from './tools'
import ToolIcon from './ToolIcon.vue'
import DropArt from './DropArt.vue'

defineProps<{error: string}>()
const kind = defineModel<Kind>({ required: true })
const ocrMode = defineModel<OcrMode>('ocrMode',{required:true})
const recognition = [
  {key:'fast',name:'快速',detail:'轻量识别，适合清晰印刷件'},
  {key:'smart',name:'智能',detail:'自动判断页面难度，复核可疑文字'},
  {key:'accurate',name:'高精度',detail:'分区放大，交叉复核小字，用时较长'},
] as const
const unwarp = defineModel<boolean>('unwarp', { required: true })
const emit = defineEmits<{select: [file: File]}>()
const current = computed(() => tools.find(item => item.key === kind.value)!)
const input = ref<HTMLInputElement>()
const dragging = ref(false)
const localError = ref('')
function pick(files?: FileList | null) {
  dragging.value = false
  if (!files?.length) return
  localError.value = ''
  if (files.length > 1) localError.value = '请每次选择一个文件。'
  else emit('select', files[0])
  if (input.value) input.value.value = ''
}
</script>

<template>
  <main class="home">
    <header class="intro">
      <h1>智能文档工作台</h1>
      <p>选择工具，在本机处理并预览文档</p>
    </header>
    <div class="tool-list" role="group" aria-label="选择文档工具">
      <button v-for="tool in tools" :key="tool.key" type="button" :aria-pressed="kind === tool.key"
              class="tool" :class="tool.key" @click="kind = tool.key; localError = ''">
        <ToolIcon :kind="tool.key"/>
        <span><strong class="desktop-title">{{tool.name}}</strong><strong class="mobile-title">{{tool.short}}</strong><small>{{tool.detail}}</small></span>
        <span class="radio"><Check v-if="kind === tool.key" :size="12" :stroke-width="3.5"/></span>
      </button>
    </div>
    <div class="drop-shell">
      <div class="drop" :class="{dragging}" @dragover.prevent="dragging = true" @dragenter.prevent="dragging = true"
           @dragleave.self="dragging = false" @drop.prevent="pick($event.dataTransfer?.files)" @click="input?.click()">
        <input ref="input" type="file" hidden :accept="current.formats" @change="pick(input?.files)" @click.stop>
        <DropArt :kind="kind" />
        <h2 class="desktop-title">{{ dragging ? '松开即可上传' : kind === 'ocr' ? '拖放图片或 PDF 到这里' : '拖放 PDF 文件到这里' }}</h2>
        <h2 class="mobile-title">{{kind === 'ocr' ? '上传图片或 PDF' : '上传 PDF 文件'}}</h2>
        <p class="limit">支持 {{kind === 'ocr' ? 'PDF、JPG、PNG' : 'PDF'}} · 最大 100 MB · 最多 150 页</p>
        <template v-if="kind==='ocr'">
          <div class="choice-strip ocr-choices" role="group" aria-label="识别模式" @click.stop>
            <button type="button" v-for="item in recognition" :key="item.key" :aria-pressed="item.key===ocrMode"
                    @click="ocrMode=item.key">{{item.name}}</button>
          </div>
          <small aria-live="polite">{{recognition.find(item=>item.key===ocrMode)?.detail}}</small>
        </template>
        <label class="unwarp" v-if="kind==='ocr'" @click.stop>
          <input type="checkbox" v-model="unwarp">书页展平 <small>{{ocrMode==='fast'?'勾选后强制展平':'默认自动判断，可强制展平'}}</small>
        </label>
        <button class="primary choose" type="button" @click.stop="input?.click()">
          <ArrowUpFromLine :size="19"/> {{ kind === 'ocr' ? '选择文件' : '选择 PDF 文件' }}
        </button>
      </div>
    </div>
    <p v-if="error || localError" class="error" role="alert"><CircleAlert :size="17"/>{{localError || error}}</p>
    <footer class="assurance"><span><ShieldCheck :size="16"/>文件仅在本地服务处理</span><i></i><span><BadgeCheck :size="16"/>任务文件 1 小时后自动清理</span></footer>
  </main>
</template>
