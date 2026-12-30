import { createApp } from 'vue'
import { createPinia } from 'pinia'
import { createRouter, createWebHistory, RouterView } from 'vue-router'
import { useAuth } from './stores/auth'
import { installSessionRefresh } from './api'
import LoginView from './views/LoginView.vue'
import ProjectsView from './views/ProjectsView.vue'
import 'element-plus/es/components/base/style/css'
import 'element-plus/es/components/button/style/css'
import 'element-plus/es/components/input/style/css'
import './style.css'

const app = createApp(RouterView)
app.use(createPinia())

const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/login', component: LoginView },
    { path: '/projects', component: ProjectsView },
    { path: '/:pathMatch(.*)*', redirect: '/projects' },
  ],
})

// 会话到期时清空用户资料，首次导航中的跳转由下面的路由守卫处理。
installSessionRefresh(() => {
  useAuth().user = null
  if (router.currentRoute.value.matched.length) void router.replace('/login')
})

/** 进入受保护页面前检查登录状态，会话恢复失败时跳转登录页。 */
router.beforeEach(async (to) => {
  const auth = useAuth()
  if (to.path === '/login') return auth.user ? '/projects' : true
  if (!auth.user) {
    // 刷新会清空内存中的用户资料，先向服务端确认会话是否仍有效。
    try {
      await auth.restore()
    } catch {
      return '/login'
    }
  }
})

app.use(router)
app.mount('#app')
