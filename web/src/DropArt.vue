<script setup lang="ts">
import type { Kind } from './api'
defineProps<{kind: Kind}>()
</script>

<template>
  <svg class="drop-art" viewBox="0 0 218 136" fill="none" aria-hidden="true">
    <defs>
      <linearGradient id="back" x1=".2" y1="0" x2=".9" y2="1">
        <stop stop-color="#6fa6ff"/><stop offset="1" stop-color="#2662f0"/>
      </linearGradient>
      <linearGradient id="front" x2=".3" y2="1">
        <stop stop-color="#94ceff"/><stop offset=".5" stop-color="#629eff"/><stop offset="1" stop-color="#3b78fa"/>
      </linearGradient>
      <linearGradient id="paper" x2=".7" y2=".9">
        <stop stop-color="#fff"/><stop offset="1" stop-color="#edf5ff"/>
      </linearGradient>
      <radialGradient id="base">
        <stop stop-color="#275fed" stop-opacity=".25"/><stop offset="1" stop-color="#275fed" stop-opacity="0"/>
      </radialGradient>
    </defs>
    <ellipse cx="110" cy="119" rx="97" ry="14" fill="url(#base)"/>
    <path d="M34 76Q30 71 32 63m3-9q8-12 22-13M177 92q18-8 14-27-2-12-19-20" stroke="#b8d5ff" stroke-width="1.5" stroke-dasharray="3 6" stroke-linecap="round"/>
    <path d="M40 27q8-1 9-10 1 9 9 10-8 1-9 10-1-9-9-10Zm134 6q5-1 6-7 1 6 6 7-5 1-6 7-1-6-6-7Z" fill="#8bbdff"/>
    <circle cx="32" cy="90" r="3" fill="#a3d1ff"/>
    <circle cx="184" cy="105" r="2.8" fill="#7faaff"/>
    <path d="M46 48q-1-10 9-10h31q5 0 9 5l6 6h53q10 0 11 9l3 50q1 11-11 11H67q-12 0-13-10Z" fill="url(#back)"/>
    <g class="paper-stack">
      <rect x="60" y="24" width="73" height="81" rx="7" transform="rotate(-9 60 24)" fill="#d4e9ff" stroke="#b4d5ff"/>
      <g transform="rotate(7 120 41)">
        <path d="M93 9h40l22 20v65H85V17a8 8 0 0 1 8-8Z" fill="url(#paper)" stroke="#b1ceff" stroke-width="1.2"/>
        <path d="M133 9v14a6 6 0 0 0 6 6h16Z" fill="#c6dfff"/>
        <path d="M99 30h21m-21 10h42m-42 10h36m-36 10h40" stroke="#c4deff" stroke-width="4" stroke-linecap="round"/>
      </g>
    </g>
    <path d="M56 70q1-8 9-8h32l7 5h62q10 0 8 11l-8 34q-2 8-11 8H64q-12 0-12-11Z" fill="url(#front)" stroke="#e4f2ff" stroke-width="1.2"/>
    <path d="M58 72q1-8 9-8h29l7 5h63" stroke="#fff" stroke-linecap="round" opacity=".45"/>
    <g stroke="white" stroke-linecap="round" stroke-linejoin="round" stroke-width="4">
      <path v-if="kind==='compress'" d="M101 81l9 9m-9 0h9v-9m14 23-9-9m9 0h-9v9"/>
      <path v-else-if="kind==='ocr'" d="M100 88v-7h7m10 0h7v7m0 10v6h-7m-10 0h-7v-6m1-5h22"/>
      <path v-else d="M112 104V81m-10 10 10-10 10 10"/>
    </g>
  </svg>
</template>
