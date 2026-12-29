<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import { Check, CircleAlert, Copy, LocateFixed, RotateCw, Save, ScanText } from 'lucide-vue-next'
import { copyText, errorText, type Block, type Task } from './api'

const props = defineProps<{task:Task, marked:string}>()
const edits = defineModel<Record<string,string>>('edits', {required:true})
const page = defineModel<number>('page', {required:true})
const emit = defineEmits<{select:[id:string,showOriginal:boolean], save:[], reprocess:[rotation:number], notice:[message:string]}>()
const list = ref<HTMLElement>()
const rotation = ref(0)
const names:Record<string,string> = {heading:'标题',title:'标题',paragraph:'正文',table:'表格',footer:'页脚',header:'页眉',list:'列表',caption:'图注',line:'文字行'}
const readable = (block:Block) => block.type !== 'image' && (!!block.text || block.edited)
const suspect = (b:Block) => !b.edited && !(b.id in edits.value) && b.confidence < .9
const all = computed(() => props.task.pages.flatMap((p,index) => p.blocks.filter(readable).map(b => ({index,b}))))
const flagged = computed(() => all.value.filter(({b}) => suspect(b)))
const blocks = computed(() => props.task.pages[page.value]?.blocks.filter(readable) || [])
const value = (b:Block) => edits.value[b.id] ?? b.text
function update(block:Block, text:string) {
  const result = {...edits.value}
  if (text === block.text) delete result[block.id]
  else result[block.id] = text
  edits.value = result
}
function updateCell(b:Block, row:number, cell:number, text:string) {
  const rows = value(b).split('\n').map(line => line.split('\t'))
  rows[row][cell] = text.replace(/[\t\r\n]/g,' ')
  update(b,rows.map(line => line.join('\t')).join('\n'))
}
function grow(el: HTMLTextAreaElement) {
  if (el.offsetWidth) {
    el.style.height = 'auto'
    el.style.height = el.scrollHeight + 2 + 'px'
  }
}
const observer = new ResizeObserver(entries => {for (const {target} of entries) {
  const el = target as HTMLTextAreaElement
  if (el.dataset.w !== String(el.clientWidth)) {
    el.dataset.w = String(el.clientWidth)
    grow(el)
  }
}})
const vFit = {
  mounted:(el: HTMLTextAreaElement) => {grow(el); observer.observe(el)},
  updated:grow, unmounted:(el: HTMLTextAreaElement) => observer.unobserve(el)
}
function locate(focus = false) {
  const selected = list.value?.querySelector<HTMLElement>('.block.active')
  if (!selected || !list.value) return
  selected.scrollIntoView({block:'nearest'})
  if (focus) selected.querySelector<HTMLElement>('textarea, input')?.focus({preventScroll:true})
}
defineExpose({locate})
watch(() => props.marked, () => locate(), {flush:'post'})
watch(page, () => {rotation.value=0; list.value?.scrollTo({top:0})})
async function nextAlert() {
  if (!flagged.value.length) return
  const current = all.value.findIndex(item => item.b.id === props.marked)
  const item = all.value.find(({b,index}, pos) => index >= page.value && pos > current && suspect(b)) ?? flagged.value[0]
  page.value = item.index
  await nextTick()
  emit('select', item.b.id, false)
  await nextTick()
  locate(true)
}
async function copy() {
  try {
    await copyText(props.task.pages.map(p=>p.blocks.filter(readable).map(value).join('\n')).join('\n\n'))
    emit('notice', '已复制全文')
  } catch(e) {emit('notice',errorText(e))}
}
</script>

<template>
  <div class="editor">
    <div class="editor-tools">
      <button class="text-button" :class="{warn:flagged.length}" :disabled="!flagged.length" @click="nextAlert" title="跳转到下一个待校对区域">
        <CircleAlert :size="15"/> {{flagged.length ? '下一处待校对（'+flagged.length+'）':'暂无低置信度文字'}}
      </button>
      <button type="button" class="text-button" :disabled="!all.length" @click="copy"><Copy :size="15"/>复制全文</button>
      <button type="button" class="text-button" :disabled="!Object.keys(edits).length" @click="emit('save')"><Save :size="15"/>保存</button>
    </div>
    <div ref="list" class="block-list">
      <p v-if="!blocks.length" class="empty"><ScanText :size="32"/>本页未提取到可编辑文字</p>
      <article v-for="(b, index) in blocks" :key="b.id" :class="{active:marked===b.id,needs:suspect(b)}" class="block">
        <header @click="emit('select', b.id, false)">
          <span>{{index+1}} · {{names[b.type] || '正文'}}</span>
          <span v-if="b.id in edits" class="pending">未保存</span>
          <span v-else-if="b.edited" class="good"><Check :size="13"/>已校对</span>
          <span v-else-if="b.confidence < 1" :class="{warn:suspect(b)}">置信度 {{(b.confidence*100).toFixed(1)}}%</span>
          <button type="button" class="text-button" @click.stop="emit('select', b.id, true)" :aria-label="'定位原稿第 '+(index+1)+' 块'"><LocateFixed :size="16"/>定位</button>
        </header>
        <div v-if="b.type === 'table'" class="cells">
          <table><tbody>
            <tr v-for="(line, r) in value(b).split('\n')" :key="r">
              <td v-for="(cell, c) in line.split('\t')" :key="c">
                <textarea v-fit :value="cell" rows="1" :aria-label="'第 '+(r+1)+' 行第 '+(c+1)+' 列'"
                          @focus="emit('select', b.id, false)" @input="updateCell(b,r,c,($event.target as HTMLTextAreaElement).value)"/>
              </td>
            </tr>
          </tbody></table>
        </div>
        <textarea v-else v-fit :value="value(b)" rows="1" placeholder="已清空，点击重新填写" :aria-label="'校对第 '+(index+1)+' 块'"
                  @focus="emit('select', b.id, false)" @input="update(b,($event.target as HTMLTextAreaElement).value)"/>
        <footer v-if="marked===b.id && (b.candidates?.length || b.id in edits)">
          <button v-if="b.id in edits" class="text-button" @click="update(b,b.text)">撤销修改</button>
          <button v-for="text in b.candidates" :key="text" class="candidate" @click="update(b,text)" title="使用此候选文字">{{text}}</button>
        </footer>
      </article>
    </div>
    <div class="editor-tools bottom">
      <RotateCw :size="15"/>
      <select v-model.number="rotation" aria-label="重新识别本页的顺时针旋转角度">
        <option :value="0">保持原方向</option>
        <option v-for="angle in [90,180,270]" :value="angle" :key="angle">顺时针 {{angle}}°</option>
      </select>
      <button type="button" class="text-button" @click="emit('reprocess',rotation)"><ScanText :size="16"/>重新识别本页</button>
    </div>
  </div>
</template>
