<script setup lang="ts">
import { ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElButton } from 'element-plus'
import Brand from '../components/Brand.vue'
import { useAuth } from '../stores/auth'
import { errorMessage } from '../api'

const auth = useAuth()
const router = useRouter()
const error = ref('')

/** 退出成功后返回登录页，失败时保留当前页面并显示提示。 */
async function logout() {
  try {
    await auth.logout()
    await router.replace('/login')
  } catch (e) {
    error.value = errorMessage(e)
  }
}
</script>

<template>
  <header>
    <Brand />
    <span>{{ auth.user?.username }}</span>
    <ElButton @click="logout">退出登录</ElButton>
  </header>
  <main class="projects">
    <h1>我的项目</h1>
    <p class="error" role="alert">{{ error }}</p>
    <p>项目管理功能尚未接入。</p>
  </main>
</template>
