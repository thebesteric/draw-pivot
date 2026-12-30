import { createApp } from 'vue'
import { createPinia } from 'pinia'
import { createRouter, createWebHistory, RouterView } from 'vue-router'
import { useAuth } from './stores/auth'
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

router.beforeEach(async (to) => {
  const auth = useAuth()
  if (to.path === '/login') return auth.user ? '/projects' : true
  if (!auth.user) {
    try {
      await auth.restore()
    } catch {
      return '/login'
    }
  }
})

app.use(router)
app.mount('#app')
