<script setup lang="ts">
import FontLibrary from '../components/FontLibrary.vue'
</script>

<template>
  <section class="surface collection" aria-label="我的字体库">
    <FontLibrary personal />
  </section>
</template>

<style scoped>
.collection { margin-top: 28px; }
</style>
