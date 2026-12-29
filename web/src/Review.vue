<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import { Download, FileOutput } from 'lucide-vue-next'
import PageView from './PageView.vue'
import ViewportTools from './ViewportTools.vue'
import Editor from './Editor.vue'
import { percent, type Format, type Task } from './api'

const props = defineProps<{task:Task, url:string, revision:number}>()
const emit = defineEmits<{generate:[format:Format], save:[], reprocess:[rotation:number], notice:[message:string]}>()
const edits = defineModel<Record<string,string>>('edits',{required:true})
const page = defineModel<number>('page',{required:true})
const marked = ref('')
const zoom = ref(1)
const isPhoto = computed(() => /\.(png|jpe?g)$/i.test(props.task.filename))
const clean = computed(() => Object.keys(edits.value).length===0)
const preview = computed(() => clean.value && props.task.result?.format==='docx' && !!props.task.result.preview)
const previewPages = ref(0)
const previewOpen = ref(preview.value)
const overlay = ref(false)
const check = computed(() => preview.value ? props.task.result?.layout_checks?.[page.value] : undefined)
// OCR exports do not have layout metrics. Compare only corresponding pages.
const comparable = computed(() => !!check.value || (preview.value && props.task.kind === 'ocr'
  && page.value < Math.min(previewPages.value, props.task.page_count)))
const previewUrl = computed(() => props.url+'/preview?v='+props.revision)
const showSource = ref(false)
const editor = ref<InstanceType<typeof Editor>>()
const operations = computed(() => props.task.pages[page.value]?.processing ?? [])
const total = computed(() => previewOpen.value ? Math.max(props.task.page_count,previewPages.value) : props.task.page_count)
function changeView(showPreview:boolean,compare=false) {
  previewOpen.value = showPreview
  overlay.value = compare
  if (!showPreview) page.value = Math.min(props.task.page_count-1,page.value)
}
function locate(id:string,original:boolean) {
  marked.value=id
  showSource.value=original
}
async function selectOnPaper(id:string) {
  changeView(false)
  locate(id,false)
  await nextTick()
  editor.value?.locate()
}
watch(previewUrl, () => { previewPages.value = 0; overlay.value = false })
watch(page, () => { marked.value='' })
watch(preview, available => { if (!available) changeView(false) })
</script>
<template>
  <div class="review">
    <div class="review-tools">
      <div class="segmented mobile-source">
        <button type="button" :aria-pressed="showSource" @click="showSource=true">原稿</button>
        <button type="button" :aria-pressed="!showSource" @click="showSource=false">结果</button>
      </div>
      <ViewportTools v-model:page="page" v-model:zoom="zoom" :count="total"/>
      <div class="actions">
        <template v-for="fmt in (['txt','docx'] as const)" :key="fmt">
          <a v-if="clean && task.result?.format===fmt" :class="fmt==='docx'?'primary':'secondary'" :href="url+'/download'" download>
            <Download :size="16"/> 下载 {{fmt==='docx'?'Word':'TXT'}}
          </a>
          <button v-else type="button" :class="fmt==='docx'?'primary':'secondary'" @click="emit('generate',fmt)">
            <FileOutput :size="16"/>生成 {{fmt==='docx'?'Word':'TXT'}}
          </button>
        </template>
      </div>
    </div>
    <div class="review-grid">
      <section class="panel" :class="{'mobile-hidden':!showSource}">
        <div class="panel-head">
          <strong>原始{{isPhoto?'图片':'文档'}}</strong>
          <small v-if="!operations.length">点击文字区域即可定位校对</small>
          <details v-else class="processing">
            <summary>识别详情</summary>
            <div>
              <p v-for="(op,i) in operations" :key="i">
                <strong>{{operations.length > 1 ? '区域 ' + (i + 1) : '本页'}}</strong>
                {{op.rotation ? '逆时针校正 ' + op.rotation + '°' : '保留原方向'}}
                <span v-if="op.unwarped"> · 已展平书页</span>
                <span v-if="op.enhanced"> · 已增强图像</span>
                <small v-if="op.confidence > 0 && op.confidence < 1">方向置信度 {{percent(op.confidence)}}</small>
              </p>
            </div>
          </details>
        </div>
        <PageView v-if="page<task.page_count" :source="url+'/source'" :image="isPhoto" :page="page" :zoom="zoom" alt="原稿"
                  :selected="marked" :marked-page="task.pages[page]" @select="selectOnPaper"/>
        <div v-else class="empty">原稿共 {{task.page_count}} 页</div>
      </section>
      <section class="panel" :class="{'mobile-hidden':showSource}">
        <div class="panel-head">
          <strong>{{previewOpen ? '转换结果' : '文字校对'}}</strong>
          <div v-if="preview" class="segmented">
            <button :aria-pressed="!previewOpen" type="button" @click="changeView(false)">校对</button>
            <button :aria-pressed="previewOpen && !(overlay && comparable)" type="button" @click="changeView(true)">Word 预览</button>
            <button v-if="comparable" :aria-pressed="overlay && comparable" type="button" @click="changeView(true,true)">叠加对照</button>
          </div>
          <small v-else-if="!clean">导出时自动保存修改</small>
          <small v-else>点击文字可直接修改</small>
        </div>
        <div v-if="previewOpen && (check || (comparable && overlay))" class="layout-check">
          <span v-if="overlay">{{previewPages && previewPages !== task.page_count ? "分页有变化，按页码对照" : "拖动分隔线"}} · 左侧原稿，右侧 Word 预览</span>
          <span v-else-if="check">{{check.pixels_equal?'本机预览像素相同':'本机预览与原稿有差异'}}</span>
          <span v-if="check">{{check.positioned?'按原稿定位':'自然排版'}} · {{check.editable_chars ? '可编辑 '+check.editable_chars+' 字符' : '未提取到可编辑文字'}}<template v-if="check.tables"> · {{check.tables}} 张可编辑表格</template><template v-if="check.raster_text"> · 部分文字或符号保留为图像</template><template v-else-if="check.graphics"> · 含图片或图形</template></span>
        </div>
        <PageView v-if="previewOpen && overlay && comparable" :source="url+'/source'" :compare="previewUrl"
                  word-compare :image="isPhoto" :page="page" :zoom="zoom" alt="原稿与 Word 预览对照"/>
        <PageView v-else-if="previewOpen" :source="previewUrl" :page="page" :zoom="zoom"
                  alt="Word 预览" @count="previewPages=$event"/>
        <Editor v-else ref="editor" v-model:page="page" v-model:edits="edits" :task="task" :marked="marked"
                @select="locate" @save="emit('save')" @reprocess="emit('reprocess',$event)" @notice="emit('notice',$event)"/>
      </section>
    </div>
  </div>
</template>

<style scoped>
.layout-check {
  display:flex;
  flex-wrap:wrap;
  gap:3px 12px;
  justify-content:space-between;
  flex:none;
  padding:7px 14px;
  background:#f4f7fc;
  color:#42546e;
  font-size:12px;
  line-height:1.5;
}
@media (max-width:400px) {
  .panel-head:has(.segmented) {flex-wrap:wrap}
}
</style>
