<script setup lang="ts">
import { computed, ref } from 'vue'
import { Check, Download, ArrowRight, Minimize2 } from 'lucide-vue-next'
import { type Task, type Mode, bytes, percent } from './api'
import { modes } from './tools'
import PageView from './PageView.vue'
import ViewportTools from './ViewportTools.vue'

const props = defineProps<{task:Task, url:string}>()
const emit = defineEmits<{compress:[bytes?:number]}>()
const mode = defineModel<Mode>('mode',{required:true})
const page = defineModel<number>('page',{required:true})
const zoom = ref(1)
const original = props.task.result?.target_bytes
const unit = ref(original && original < 1048576 ? 'KB' : 'MB')
const amount = ref(original ? String(original/(unit.value==='KB'?1024:1048576)) : '')
const cap = computed(()=>amount.value==='' ? undefined : Math.floor(Number(amount.value)*(unit.value==='KB'?1024:1048576)))
const invalid = computed(()=>cap.value!==undefined && (!Number.isFinite(cap.value)||cap.value<1||cap.value>104857600))
const target = ref(false)
const variant = computed(()=>target.value && props.task.result?.target_version ? '?version=target' : '')
const result = computed(() => {
  const data=props.task.result
  if (!variant.value || !data?.target_version) return data
  return {...data,...data.target_version,mode:undefined,ratio:1-data.target_version.size/props.task.size}
})
const analysis = computed(() => props.task.analysis)
const check = computed(() => result.value?.checks?.find(item=>item.page === page.value+1))
const usedMode = computed(() => modes.find(m=>m.key === result.value?.mode)?.name)
</script>
<template>
  <div class="compare-grid" :class="{'has-result':!!result}">
    <div v-if="result" class="mobile-savings">
      <strong>{{ result.ratio>0 ? '节省 '+percent(result.ratio) : '保留原文件' }}</strong>
      <span>{{bytes(task.size)}} <ArrowRight :size="15"/> {{bytes(result.size)}}</span>
    </div>
    <section class="panel">
      <div class="panel-head">
        <div class="labels"><strong>原稿</strong><template v-if="result"><i/> <strong>压缩后</strong></template></div>
        <ViewportTools v-model:page="page" v-model:zoom="zoom" :count="task.page_count"/>
      </div>
      <PageView :source="url+'/source'" :page="page" :zoom="zoom" alt="PDF 原稿"
                 :compare="result ? url+'/preview'+variant : undefined"/>
      <small v-if="result" class="hint">左右拖动分隔线，对比同一位置的细节</small>
    </section>
    <aside class="panel compression">
      <template v-if="result">
        <h2>压缩结果</h2>
        <div v-if="result.target_version" class="choice-strip" role="group" aria-label="预览与下载版本">
          <button type="button" :aria-pressed="!target" @click="target=false">高清版</button>
          <button type="button" :aria-pressed="target" @click="target=true">目标大小版</button>
        </div>
        <div class="statistics">
          <strong>{{result.ratio>0 ? '节省 '+percent(result.ratio) : '已保留原文件'}}</strong>
          <span>{{bytes(task.size)}} <ArrowRight :size="16"/> {{bytes(result.size)}}</span>
          <small>{{result.ratio>0 ? '减少 '+bytes(task.size-result.size) : '当前设置无法继续减小文件'}}</small>
          <small v-if="usedMode"> · 实际采用{{usedMode}}模式</small>
          <p v-if="result.target_bytes" class="cap-status" aria-live="polite">
            {{result.size<=result.target_bytes?'已达标':result.target_version?'高清版超过上限，请切换目标大小版':'未达目标'}}
            · {{result.size.toLocaleString()}} / {{result.target_bytes.toLocaleString()}} 字节
          </p>
        </div>
        <details v-if="check">
          <summary>第 {{page + 1}} 页质量检查</summary>
          <dl>
            <dt>图像结构相似度</dt><dd>{{percent(check.ssim)}}</dd>
            <dt>页面尺寸与文字层</dt><dd>一致</dd>
            <template v-if="check.drift>0"><dt>抽样文字识别差异</dt><dd>{{percent(check.drift)}}</dd></template>
          </dl>
        </details>
      </template>
      <template v-if="analysis">
        <h2>文档分析</h2>
        <dl>
          <dt>内嵌图片</dt><dd>{{analysis.image_count}} 张</dd>
          <dt>图片占用</dt><dd>{{bytes(analysis.image_bytes)}}</dd>
          <dt>文字数据</dt><dd>{{bytes(analysis.text_bytes)}}</dd>
          <dt>重复图片</dt><dd>{{analysis.duplicate_count}} 张</dd>
          <dt v-if="!result">预计可节省</dt><dd v-if="!result">约 {{percent(analysis.savings_estimate)}}</dd>
        </dl>
        <details v-if="analysis.images.length">
          <summary>查看图片分辨率与格式</summary>
          <div class="image-info"><p v-for="(image,i) in analysis.images" :key="i">
            <span>{{image.width}} × {{image.height}} · {{image.format}}</span><span>{{bytes(image.bytes)}}</span>
          </p></div>
        </details>
      </template>
      <h2>压缩模式</h2>
      <div class="mode-list">
        <button v-for="item in modes" :key="item.key" type="button" :aria-pressed="item.key===mode" @click="mode=item.key">
          <span class="radio"><Check v-if="mode===item.key" :size="12" :stroke-width="3"/></span>
          <span><strong>{{item.name}}</strong><small>{{item.description}}</small></span>
        </button>
      </div>
      <h2><label for="size-cap">大小上限 <small>可选</small></label></h2>
      <div class="size-cap">
        <input id="size-cap" type="number" inputmode="decimal" min="0" step="any" placeholder="不限" v-model="amount" :aria-invalid="invalid">
        <select v-model="unit" aria-label="大小单位"><option>MB</option><option>KB</option></select>
      </div>
      <small>{{invalid?'请输入大于 0 且不超过 100 MB 的上限': '1 MB = 1,024 KB，1 KB = 1,024 字节'}}</small>
      <div class="actions">
        <span v-if="!result" class="mode-note">当前选择{{modes.find(item=>item.key===mode)?.name}}模式</span>
        <button type="button" :disabled="invalid" :class="result?'secondary':'primary'" @click="emit('compress',cap)">
          <Minimize2 :size="17"/>{{result?'重新压缩':'开始压缩'}}
        </button>
        <a v-if="result" class="primary" :href="url+'/download'+variant" download><Download :size="17"/>下载{{result.target_version?(target?'目标版':'高清版'):' PDF'}}</a>
      </div>
    </aside>
  </div>
</template>
