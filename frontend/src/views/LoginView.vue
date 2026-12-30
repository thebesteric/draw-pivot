<script setup lang="ts">
import { ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElButton, ElInput } from 'element-plus'
import Brand from '../components/Brand.vue'
import { useAuth } from '../stores/auth'
import { errorMessage } from '../api'

const auth = useAuth()
const router = useRouter()
const username = ref('')
const password = ref('')
const pending = ref(false)
const error = ref('')

/** 校验并提交登录表单，登录成功后进入项目列表。 */
async function submit() {
  // 请求完成前忽略重复提交，避免多次创建会话。
  if (pending.value) return
  if (!username.value.trim() || !password.value) {
    error.value = '请输入用户名和密码'
    return
  }
  pending.value = true
  error.value = ''
  try {
    await auth.login(username.value.trim(), password.value)
    await router.replace('/projects')
  } catch (e) {
    error.value = errorMessage(e)
  } finally {
    pending.value = false
  }
}
</script>

<template>
  <main class="login">
    <section class="panel">
      <Brand />
      <form @submit.prevent="submit">
        <h1>登录工作台</h1>
        <p>使用你的 Draw Pivot 账号继续</p>
        <label for="username">用户名</label>
        <ElInput id="username" v-model="username" autocomplete="username" maxlength="64" placeholder="请输入用户名" />
        <label for="password">密码</label>
        <ElInput id="password" v-model="password" type="password" show-password autocomplete="current-password" maxlength="256" placeholder="请输入密码" />
        <ElButton type="primary" native-type="submit" :loading="pending">登录</ElButton>
        <div class="error" role="alert">{{ error }}</div>
      </form>
    </section>
    <aside class="blueprint" aria-hidden="true">
      <div class="legend"><span>DRAW PIVOT</span><span>INTERIOR DESIGN</span></div>
      <img src="../assets/plan.svg" alt="" />
      <div class="caption"><span>01　平面布置图</span><span>A-01　 /　1 : 100</span></div>
    </aside>
  </main>
</template>
