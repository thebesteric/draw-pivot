<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'

/** 展示用房间标注项，对应施工图平面中的三个典型空间。 */
interface RoomPreview {
  id: 'dining' | 'bedroom' | 'living'
  name: string
  area: string
  polygon: string
  badge: [number, number]
  door: [number, number, number, number]
}

const rooms: RoomPreview[] = [
  {
    id: 'dining',
    name: '餐厅 01',
    area: '22.23 m²',
    polygon: '292,279 566,279 566,456 292,456',
    badge: [429, 303],
    door: [288, 307, 288, 352],
  },
  {
    id: 'bedroom',
    name: '主卧 02',
    area: '18.60 m²',
    polygon: '69,99 284,99 284,271 69,271',
    badge: [176, 182],
    door: [288, 214, 288, 259],
  },
  {
    id: 'living',
    name: '客厅 03',
    area: '24.15 m²',
    polygon: '69,279 284,279 284,456 69,456',
    badge: [176, 303],
    door: [288, 307, 288, 352],
  },
]

const activeId = ref<RoomPreview['id']>('dining')
const paused = ref(false)
const activeRoom = computed(() => rooms.find(item => item.id === activeId.value) ?? rooms[0])
let timer: number | undefined

/** 选中展示房间并暂停自动轮播，避免打断用户查看。 */
function selectRoom(id: RoomPreview['id']) {
  activeId.value = id
  paused.value = true
}

onMounted(() => {
  // 尊重系统减少动态效果偏好，仅在允许动画时缓慢切换高亮空间。
  if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) return
  timer = window.setInterval(() => {
    if (paused.value) return
    const index = rooms.findIndex(item => item.id === activeId.value)
    activeId.value = rooms[(index + 1) % rooms.length].id
  }, 4600)
})

onBeforeUnmount(() => {
  if (timer !== undefined) window.clearInterval(timer)
})
</script>

<template>
  <aside class="draft-sheet" aria-label="室内施工图示意" @mouseenter="paused = true" @mouseleave="paused = false">
    <div class="sheet-frame">
      <header class="sheet-head">
        <span class="sheet-code">DWG PLAN PREVIEW · 01</span>
        <div class="room-tabs" role="tablist" aria-label="示意房间切换">
          <button v-for="room in rooms" :key="room.id" type="button" role="tab" :aria-selected="activeId === room.id"
            @click="selectRoom(room.id)">
            {{ room.name.split(' ')[0] }}
          </button>
        </div>
        <span class="sheet-status" aria-live="polite">
          <i aria-hidden="true"></i>已识别 {{ activeRoom.area }}
        </span>
      </header>

      <div class="plan-stage">
        <svg viewBox="0 0 640 560" fill="none" stroke="#7b7468" stroke-width="1.3" class="plan-svg" aria-hidden="true">
          <defs>
            <pattern id="login-plan-tiles" width="26" height="26" patternUnits="userSpaceOnUse">
              <path d="M0 26V0H26" opacity=".28" />
            </pattern>
            <g id="login-plan-door">
              <path d="M0 0v-45" />
              <path d="M0-45A45 45 0 0 1 45 0" stroke-dasharray="3 2" />
            </g>
            <g id="login-plan-chair">
              <rect width="26" height="25" rx="6" />
              <path d="M3 4H23" />
            </g>
            <g id="login-plan-bed">
              <rect width="116" height="132" rx="3" />
              <rect x="7" y="5" width="48" height="25" rx="6" />
              <rect x="61" y="5" width="48" height="25" rx="6" />
              <path d="M0 32H116M0 46H116M25 132L116 78M40 132L116 87" />
              <path d="M-36 0h32v32h-32zM120 0h32v32h-32z" />
              <circle cx="-20" cy="16" r="10" /><circle cx="136" cy="16" r="10" />
            </g>
            <g id="login-plan-tick"><path d="M-5 5L5-5" stroke-width="2.1" /></g>
          </defs>

          <!-- 尺寸链与标尺 -->
          <g opacity=".72" stroke-width="1">
            <path d="M65 86V21M570 86V21M288 86V52M424 86V52M60 31H575M60 63H575M60 495H575M65 472V507M570 472V507M65 522H570M65 515V529M570 515V529" />
            <path d="M580 95H620M580 275H620M580 460H620M607 90V465M54 95H18M54 460H18M29 90V465" />
            <use href="#login-plan-tick" x="65" y="31" /><use href="#login-plan-tick" x="570" y="31" />
            <use href="#login-plan-tick" x="65" y="63" /><use href="#login-plan-tick" x="288" y="63" />
            <use href="#login-plan-tick" x="424" y="63" /><use href="#login-plan-tick" x="570" y="63" />
            <use href="#login-plan-tick" x="607" y="95" /><use href="#login-plan-tick" x="607" y="275" /><use href="#login-plan-tick" x="607" y="460" />
            <use href="#login-plan-tick" x="29" y="95" /><use href="#login-plan-tick" x="29" y="460" />
            <use href="#login-plan-tick" x="65" y="495" /><use href="#login-plan-tick" x="570" y="495" />
          </g>

          <g stroke="none" fill="#7d776b" font-family="ui-monospace, Consolas, monospace" font-size="13" text-anchor="middle">
            <text x="317" y="24">10100</text><text x="177" y="57">4460</text>
            <text x="356" y="57">2720</text><text x="497" y="57">2920</text>
            <text x="317" y="488">10100</text><text transform="translate(22 277) rotate(-90)">7300</text>
            <text transform="translate(601 185) rotate(-90)">3600</text><text transform="translate(601 368) rotate(-90)">3700</text>
          </g>

          <!-- 可点选高亮的三个房间轮廓 -->
          <polygon v-for="room in rooms" :key="room.id" :points="room.polygon"
            class="room-zone" :class="{ active: activeId === room.id }"
            @click="selectRoom(room.id)" />

          <!-- 当前房间关联门洞高亮 -->
          <line :x1="activeRoom.door[0]" :y1="activeRoom.door[1]" :x2="activeRoom.door[2]" :y2="activeRoom.door[3]"
            stroke="#d65a13" stroke-width="5.5" stroke-linecap="round" class="door-mark" />

          <!-- 墙体与铺贴 -->
          <path d="M65 95H570V460H65Z" stroke="#4a463d" stroke-width="4.5" pointer-events="none" />
          <path d="M65 95H570V460H65Z" stroke="#4a463d" stroke-width="8" stroke-dasharray="60 105 145 75 178 98 172 110 236 125 145 90 201" pointer-events="none" />
          <path d="M288 95V214M288 259V275H65M424 95V275H414M369 275H288M288 460V352M288 307V275" stroke="#4a463d" stroke-width="6.5" pointer-events="none" />
          <path d="M288 95H424V275H288ZM424 95H570V220H424Z" fill="url(#login-plan-tiles)" stroke="none" pointer-events="none" />
          <path d="M565 327h12v55h-12z" fill="#f3f1ea" stroke="none" pointer-events="none" />

          <!-- 门扇与室内家具 -->
          <g pointer-events="none">
            <use href="#login-plan-door" transform="translate(288 214) rotate(90) scale(1 -1)" />
            <use href="#login-plan-door" x="369" y="275" />
            <use href="#login-plan-door" transform="translate(288 352) rotate(-90)" />
            <use href="#login-plan-door" transform="translate(570 327) rotate(90) scale(1.22 -1.22)" />
            <use href="#login-plan-bed" x="112" y="100" />
            <path d="M70 239H224V270H70ZM70 239L224 270M70 270L224 239" />
            <rect x="297" y="104" width="118" height="65" rx="8" />
            <rect x="303" y="110" width="106" height="53" rx="14" />
            <circle cx="393" cy="137" r="5" />
            <path d="M294 195h14v37h-14zM308 199H327a15 15 0 0 1 0 29H308Z" />
            <rect x="383" y="182" width="36" height="75" /><ellipse cx="400" cy="219" rx="12" ry="22" />
            <path d="M429 100v34h101v87h35V100Z M530 134l35-34" />
            <rect x="451" y="106" width="52" height="22" rx="4" />
            <circle cx="547" cy="159" r="10" /><circle cx="547" cy="187" r="10" />
            <rect x="355" y="341" width="117" height="59" rx="8" />
            <use href="#login-plan-chair" x="368" y="313" /><use href="#login-plan-chair" x="432" y="313" />
            <use href="#login-plan-chair" transform="translate(394 429) rotate(180)" /><use href="#login-plan-chair" transform="translate(458 429) rotate(180)" />
            <path d="M538 395h27v60h-27zM538 395l27 60M538 455l27-60" />
            <rect x="108" y="306" width="123" height="128" stroke-dasharray="4 3" />
            <rect x="76" y="290" width="51" height="156" rx="6" />
            <path d="M86 290V446M86 300H127M86 345H127M86 390H127M86 436H127" />
            <rect x="153" y="327" width="46" height="86" rx="19" />
            <circle cx="176" cy="348" r="11" />
            <path d="M258 309h25v118h-25zM267 329h5v78h-5z" />
          </g>

          <!-- 基准控制点 -->
          <g stroke="#a34626" stroke-width="1.8" pointer-events="none">
            <path d="M53 95H77M65 83V107M558 460H582M570 448V472" />
            <circle cx="65" cy="95" r="10" /><circle cx="570" cy="460" r="10" />
          </g>

          <!-- 当前房间面积浮标 -->
          <g :transform="'translate(' + activeRoom.badge[0] + ' ' + activeRoom.badge[1] + ')'" pointer-events="none">
            <rect x="-72" y="-13" width="144" height="25" rx="4" fill="#fffefa" stroke="#a34626" stroke-width="1.2" />
            <text x="0" y="3.5" stroke="none" fill="#a34626" font-family="ui-monospace, 'PingFang SC', sans-serif" font-size="12" font-weight="600" text-anchor="middle">
              {{ activeRoom.name }} · {{ activeRoom.area }}
            </text>
          </g>
        </svg>
      </div>

      <footer class="title-block">
        <div class="tb-main">
          <strong>室内施工图协作与空间模型</strong>
          <small>原图精准预览 · 多房间识别校正 · 交付可编辑 DWG</small>
        </div>
        <div class="tb-meta">
          <span>SCALE</span>
          <b>1 : 50</b>
        </div>
        <div class="tb-meta tb-no">
          <span>DRAWING NO.</span>
          <b>A-101</b>
        </div>
      </footer>
    </div>
  </aside>
</template>

<style scoped>
.draft-sheet {
  position: relative;
  display: flex;
  min-width: 0;
  padding: clamp(20px, 2.4vw, 32px);
  background-color: var(--wash);
  background-image: radial-gradient(#cfc9bc 0.9px, transparent 0.9px);
  background-size: 22px 22px;
}

.sheet-frame {
  position: relative;
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  padding: clamp(20px, 2.4vw, 32px);
  border: 1px solid #d5d1c7;
  background: #f5f3ecbf;
  border-radius: 3px;
}

/* 四角制图裁切准星，强化工程图框秩序感。 */
.sheet-frame::before,
.sheet-frame::after {
  content: '';
  position: absolute;
  inset: -1px;
  pointer-events: none;
  background:
    linear-gradient(var(--accent), var(--accent)) top left / 10px 1.5px no-repeat,
    linear-gradient(var(--accent), var(--accent)) top left / 1.5px 10px no-repeat,
    linear-gradient(var(--accent), var(--accent)) top right / 10px 1.5px no-repeat,
    linear-gradient(var(--accent), var(--accent)) top right / 1.5px 10px no-repeat;
  opacity: .55;
}

.sheet-frame::after {
  background:
    linear-gradient(var(--accent), var(--accent)) bottom left / 10px 1.5px no-repeat,
    linear-gradient(var(--accent), var(--accent)) bottom left / 1.5px 10px no-repeat,
    linear-gradient(var(--accent), var(--accent)) bottom right / 10px 1.5px no-repeat,
    linear-gradient(var(--accent), var(--accent)) bottom right / 1.5px 10px no-repeat;
}

.sheet-head {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 10px 14px;
  padding-bottom: 12px;
  border-bottom: 1px solid #d8d4ca;
  font-size: 12px;
  color: var(--muted);
}

.sheet-code {
  font-family: ui-monospace, 'Cascadia Mono', Consolas, monospace;
  letter-spacing: .08em;
  font-size: 11.5px;
}

.room-tabs {
  display: inline-flex;
  align-items: center;
  gap: 3px;
  padding: 2px;
  background: var(--paper);
  border: 1px solid var(--line);
  border-radius: 5px;
}

.room-tabs button {
  border: 0;
  background: transparent;
  color: var(--muted);
  font: inherit;
  font-size: 12px;
  padding: 3px 9px;
  border-radius: 3px;
  cursor: pointer;
  transition: background-color .15s ease, color .15s ease;
}

.room-tabs button:hover {
  color: var(--ink);
}

.room-tabs button[aria-selected=true] {
  background: var(--surface);
  color: var(--accent);
  font-weight: 600;
  box-shadow: 0 1px 2px #29292314;
}

.sheet-status {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  color: var(--accent);
  font-weight: 500;
  font-variant-numeric: tabular-nums;
}

.sheet-status i {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: currentColor;
}

.plan-stage {
  flex: 1;
  display: grid;
  place-items: center;
  padding-block: 14px;
  min-height: 0;
}

.plan-svg {
  width: 100%;
  max-width: min(660px, 92%);
  max-height: 64dvh;
  height: auto;
  display: block;
}

.room-zone {
  fill: #a34626;
  fill-opacity: 0;
  stroke: #a34626;
  stroke-opacity: 0;
  stroke-width: 2;
  stroke-dasharray: 6 4;
  cursor: pointer;
  transition: fill-opacity .2s ease, stroke-opacity .2s ease;
}

.room-zone:hover {
  fill-opacity: .06;
  stroke-opacity: .35;
}

.room-zone.active {
  fill-opacity: .14;
  stroke-opacity: .95;
}

.door-mark {
  transition: opacity .2s ease;
}

.title-block {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto auto;
  border: 1px solid #d5d1c7;
  background: var(--surface);
  border-radius: 3px;
}

.tb-main {
  padding: 11px 15px;
  min-width: 0;
}

.tb-main strong {
  display: block;
  font-size: 13px;
  font-weight: 600;
  color: var(--ink);
}

.tb-main small {
  display: block;
  margin-top: 3px;
  font-size: 12px;
  color: var(--muted);
  line-height: 1.5;
}

.tb-meta {
  display: flex;
  flex-direction: column;
  justify-content: center;
  align-items: flex-end;
  padding: 10px 14px;
  border-left: 1px solid var(--line);
  font-family: ui-monospace, 'Cascadia Mono', Consolas, monospace;
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}

.tb-meta span {
  font-size: 10.5px;
  letter-spacing: .06em;
  color: var(--muted);
}

.tb-meta b {
  margin-top: 2px;
  font-size: 12.5px;
  font-weight: 600;
  color: var(--ink);
}

.tb-no b {
  color: var(--accent);
}

@media (max-width: 1080px) {
  .title-block {
    grid-template-columns: minmax(0, 1fr) auto;
  }
  .tb-meta:not(.tb-no) {
    display: none;
  }
}

@media (prefers-reduced-motion: reduce) {
  .room-tabs button,
  .room-zone,
  .door-mark {
    transition: none;
  }
}
</style>
