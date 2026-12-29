<script setup lang="ts">
import { ChevronLeft, ChevronRight, Minus, Plus } from 'lucide-vue-next'
defineProps<{count:number}>()
const page = defineModel<number>('page', {required:true})
const zoom = defineModel<number>('zoom', {required:true})
function jump(el: HTMLInputElement, total: number) {
  page.value = Math.max(0, Math.min(total - 1, Math.round(Number(el.value) || 1) - 1))
  el.value = String(page.value + 1)
}
</script>
<template>
  <div class="view-tools">
    <button type="button" class="icon" aria-label="上一页" :disabled="page<=0" @click="page--"><ChevronLeft/></button>
    <span class="page-count">
      <input aria-label="当前页码" inputmode="numeric" :value="page + 1" @change="jump($event.target as HTMLInputElement, count)" @keydown.enter="($event.target as HTMLInputElement).blur()">
      / {{count}}
    </span>
    <button type="button" class="icon" aria-label="下一页" :disabled="page+1>=count" @click="page++"><ChevronRight/></button>
    <i/>
    <button type="button" class="icon" aria-label="缩小" :disabled="zoom<=.5" @click="zoom-=.25"><Minus/></button>
    <button type="button" title="还原缩放" class="text-button scale" @click="zoom=1">{{Math.round(zoom*100)}}%</button>
    <button type="button" class="icon" aria-label="放大" :disabled="zoom>=4" @click="zoom+=.25"><Plus/></button>
  </div>
</template>
