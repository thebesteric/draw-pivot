<script setup lang="ts">
import { onMounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { ElButton, ElIcon, ElInput, type InputInstance } from 'element-plus'
import { Lock, User, WarningFilled } from '@element-plus/icons-vue'
import Brand from '../components/Brand.vue'
import LoginPlanShowcase from '../components/LoginPlanShowcase.vue'
import { useAuth } from '../stores/auth'
import { errorMessage } from '../api'

const auth = useAuth()
const router = useRouter()
const username = ref('')
const password = ref('')
const pending = ref(false)
const error = ref('')
const capsLock = ref(false)
const usernameInput = ref<InputInstance>()
const passwordInput = ref<InputInstance>()

// 修改任一输入时清理旧错误提示，避免误导后续重试。
watch([username, password], () => {
  if (error.value) error.value = ''
})

onMounted(() => {
  if (!username.value) usernameInput.value?.focus()
})

/** 在密码输入期间检测系统大写锁定状态，降低输错密码概率。 */
function syncCapsLock(event: Event | KeyboardEvent) {
  if (event instanceof KeyboardEvent) capsLock.value = event.getModifierState('CapsLock')
}

/** 用户名栏按回车时若密码为空则平滑切到密码框，否则直接提交。 */
function nextOrSubmit() {
  if (!password.value) passwordInput.value?.focus()
  else void submit()
}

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
  <main class="login-page">
    <div class="login-shell">
      <LoginPlanShowcase class="login-visual" />

      <section class="login-panel" aria-label="账号登录">
        <header class="panel-head">
          <Brand />
          <span class="suite-tag">室内施工图工作台</span>
        </header>

        <form class="login-form" @submit.prevent="submit">
          <div class="form-intro">
            <span class="eyebrow">WORKSPACE ACCESS</span>
            <h1>登录工作台</h1>
            <p>使用你的 Draw Pivot 账号进入施工图项目</p>
          </div>

          <div class="field-group">
            <label for="username">用户名</label>
            <ElInput id="username" ref="usernameInput" v-model="username" :prefix-icon="User"
              autocomplete="username" maxlength="64" placeholder="请输入用户名"
              @keydown.enter.prevent="nextOrSubmit" />
          </div>

          <div class="field-group">
            <div class="label-row">
              <label for="password">密码</label>
              <span v-if="capsLock" class="caps-hint" role="status">
                <ElIcon><WarningFilled /></ElIcon>大写锁定已开启
              </span>
            </div>
            <ElInput id="password" ref="passwordInput" v-model="password" :prefix-icon="Lock"
              type="password" show-password autocomplete="current-password" maxlength="256" placeholder="请输入密码"
              @keydown="syncCapsLock" @keyup="syncCapsLock" @blur="capsLock = false" />
          </div>

          <ElButton class="submit-btn" type="primary" native-type="submit" :loading="pending">登录</ElButton>

          <div class="error-slot" role="alert">
            <p v-if="error" class="login-error">
              <ElIcon><WarningFilled /></ElIcon>
              <span>{{ error }}</span>
            </p>
          </div>

          <p class="account-note">账号由管理员在后台创建与授权；如需开通或重置密码，请联系项目管理员。</p>
        </form>

        <footer class="panel-foot" aria-hidden="true">
          <span>SHEET · LOGIN</span>
          <span>UNIT · MM</span>
        </footer>
      </section>
    </div>
  </main>
</template>

<style scoped>
.login-page {
  min-height: 100dvh;
  width: 100%;
  background: var(--paper);
}

.login-shell {
  width: 100%;
  min-height: 100dvh;
  display: grid;
  grid-template-columns: 56fr 44fr;
}

.login-panel {
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  min-width: 0;
  padding: clamp(28px, 3.2vw, 48px) clamp(28px, 4vw, 56px);
  background: var(--surface);
  border-left: 1px solid var(--line);
}

.panel-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
}

.suite-tag {
  font-size: 12px;
  color: var(--muted);
  padding: 4px 9px;
  border-radius: 4px;
  background: var(--wash);
}

.login-form {
  width: min(100%, 360px);
  margin: auto;
  padding: clamp(28px, 4vh, 44px) 0;
}

.form-intro {
  margin-bottom: 28px;
}

.eyebrow {
  display: block;
  margin-bottom: 8px;
  font-family: ui-monospace, 'Cascadia Mono', Consolas, monospace;
  font-size: 11px;
  letter-spacing: .16em;
  color: var(--accent);
}

.form-intro h1 {
  font-size: clamp(28px, 2.4vw, 33px);
  line-height: 1.25;
}

.form-intro p {
  margin-top: 10px;
  font-size: 14px;
  line-height: 1.6;
}

.field-group + .field-group {
  margin-top: 20px;
}

.label-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
}

.login-form label {
  display: block;
  margin-bottom: 8px;
  font-size: 13.5px;
  font-weight: 500;
  color: var(--ink);
}

.label-row label {
  margin-bottom: 0;
}

.label-row {
  margin-bottom: 8px;
}

.caps-hint {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  font-size: 12px;
  color: var(--amber);
}

.login-form :deep(.el-input) {
  --el-input-height: 44px;
  --el-input-bg-color: var(--surface);
  --el-input-focus-border-color: var(--accent);
}

.login-form :deep(.el-input__wrapper) {
  padding-inline: 13px;
  border-radius: 5px;
}

.login-form :deep(.el-input__wrapper.is-focus) {
  box-shadow: 0 0 0 1px var(--accent) inset, 0 0 0 3px var(--tint);
}

.login-form :deep(.el-input__prefix-inner) {
  color: var(--muted);
}

.submit-btn {
  width: 100%;
  height: 44px;
  margin-top: 28px;
  font-size: 15px;
  letter-spacing: .14em;
  border-radius: 5px;
}

.error-slot {
  min-height: 40px;
  margin-top: 12px;
  display: flex;
  align-items: flex-start;
}

.login-error {
  width: 100%;
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 8px 11px;
  border-radius: 5px;
  background: #fbecee;
  border: 1px solid #ecc6cc;
  color: #a32638;
  font-size: 13px;
  line-height: 1.5;
}

.login-error .el-icon {
  flex: none;
  font-size: 15px;
}

.account-note {
  margin-top: 14px;
  padding-top: 16px;
  border-top: 1px solid var(--line);
  font-size: 12px;
  line-height: 1.65;
  color: var(--muted);
}

.panel-foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  font-family: ui-monospace, 'Cascadia Mono', Consolas, monospace;
  font-size: 11px;
  letter-spacing: .06em;
  color: #9b9589;
}

@media (max-width: 1080px) {
  .login-shell {
    grid-template-columns: 52fr 48fr;
  }
}

@media (max-width: 860px) {
  .login-shell {
    min-height: 100dvh;
    grid-template-columns: 1fr;
  }

  .login-visual {
    display: none;
  }

  .login-panel {
    border-left: 0;
    padding: 20px 22px max(20px, env(safe-area-inset-bottom));
    background-color: var(--paper);
    background-image: radial-gradient(#d4cfc3 0.9px, transparent 0.9px);
    background-size: 22px 22px;
  }

  .panel-head {
    padding-bottom: 16px;
    border-bottom: 1px solid var(--line);
  }

  .login-form {
    padding: 28px 0 18px;
  }

  .form-intro {
    margin-bottom: 24px;
  }

  .form-intro h1 {
    font-size: 27px;
  }
}
</style>
