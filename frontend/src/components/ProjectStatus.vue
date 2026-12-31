<script setup lang="ts">
defineProps<{ completed: boolean }>()
</script>

<template>
  <span class="project-status" :class="{ completed }">{{ completed ? '已完成' : '未完成' }}</span>
</template>
