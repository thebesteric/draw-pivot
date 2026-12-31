<script setup lang="ts">
import { ref } from 'vue'
import type { DrawingGroup, GroupInput, RoomCatalog } from '../api/room'

defineProps<{ catalog: RoomCatalog; writable: boolean; busy: boolean }>()
const emit = defineEmits<{
  save: [values: GroupInput, previous?: DrawingGroup]
  remove: [group: DrawingGroup]
  filter: [group: DrawingGroup]
}>()
const editing = ref<DrawingGroup>()
const form = ref<GroupInput>()

/** 使用独立副本，取消编辑时不修改列表和房间归属。 */
function begin(group?: DrawingGroup) {
  editing.value = group
  form.value = { floor: group?.floor ?? '', zone: group?.zone ?? '', scheme: group?.scheme ?? '' }
}

/** 由上层在服务器提交成功后关闭表单，冲突时保留输入内容。 */
function finish() {
  form.value = undefined
  editing.value = undefined
}
defineExpose({ finish })
</script>

<template>
  <div class="groups">
    <form v-if="form" @submit.prevent="emit('save', form, editing)">
      <strong>{{ editing ? '编辑分组' : '新建分组' }}</strong>
      <label>楼层<input v-model.trim="form.floor" list="room-floors" maxlength="64" required placeholder="例如 10 层" /></label>
      <label>区域<input v-model.trim="form.zone" list="room-zones" maxlength="64" required placeholder="例如 东区" /></label>
      <label>方案<input v-model.trim="form.scheme" list="room-schemes" maxlength="64" required placeholder="例如 方案 A" /></label>
      <datalist id="room-floors"><option v-for="s in new Set(catalog.groups.map(g => g.floor))" :key="s">{{ s }}</option></datalist>
      <datalist id="room-zones"><option v-for="s in new Set(catalog.groups.map(g => g.zone))" :key="s">{{ s }}</option></datalist>
      <datalist id="room-schemes"><option v-for="s in new Set(catalog.groups.map(g => g.scheme))" :key="s">{{ s }}</option></datalist>
      <p v-if="editing">修改后同组所有房间会一并调整。</p>
      <div class="actions">
        <button type="button" :disabled="busy" @click="finish">取消</button>
        <button class="primary" type="submit" :disabled="busy || !form.floor || !form.zone || !form.scheme">保存分组</button>
      </div>
    </form>
    <template v-else>
      <div v-if="writable" class="actions"><button class="primary" :disabled="busy" @click="begin()">＋ 新建分组</button></div>
      <p v-if="!catalog.groups.length">可先建楼层、区域和方案分组，也可直接新增房间使用默认分组。</p>
      <article v-for="g in catalog.groups" :key="g.id">
        <strong>{{ g.floor }} · {{ g.zone }} · {{ g.scheme }}</strong>
        <p>{{ catalog.rooms.filter(r => r.group_id === g.id).length }} 个房间
          <template v-if="g.basis"> · 1 单位 = {{ +g.basis.to_mm[0].toPrecision(8) }} mm</template>
        </p>
        <div class="actions">
          <button @click="emit('filter', g)">查看房间</button>
          <template v-if="writable">
            <button :disabled="busy" @click="begin(g)">编辑分组</button>
            <button :disabled="busy || catalog.rooms.some(r => r.group_id === g.id)" @click="emit('remove', g)">删除分组</button>
          </template>
        </div>
      </article>
    </template>
  </div>
</template>

<style scoped>
article, form { padding: 10px 0; border-top: 1px solid var(--line); }
label { display: flex; align-items: center; gap: 10px; margin: 9px 0; }
input { flex: 1; min-width: 0; padding: 6px 8px; border: 1px solid var(--line); border-radius: 5px; background: var(--surface); }
.actions { display: flex; gap: 6px; margin: 8px 0; flex-wrap: wrap; }
p { margin: 5px 0; font-size: 12px; color: var(--muted); }
</style>
