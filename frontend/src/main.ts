import { createApp } from 'vue'
import { createPinia } from 'pinia'
import { RouterView } from 'vue-router'
import { router } from './router'
import { useAuth } from './stores/auth'
import { installSessionRefresh } from './api'
import 'element-plus/es/components/base/style/css'
import 'element-plus/es/components/button/style/css'
import 'element-plus/es/components/checkbox/style/css'
import 'element-plus/es/components/dialog/style/css'
import 'element-plus/es/components/drawer/style/css'
import 'element-plus/es/components/icon/style/css'
import 'element-plus/es/components/input/style/css'
import 'element-plus/es/components/message/style/css'
import 'element-plus/es/components/pagination/style/css'
import 'element-plus/es/components/scrollbar/style/css'
import 'element-plus/es/components/table/style/css'
import 'element-plus/es/components/table-column/style/css'
import 'element-plus/es/components/tooltip/style/css'
import './styles/base.css'
import './styles/projects.css'
import './styles/workbench.css'

const app = createApp(RouterView)
app.use(createPinia())

// 会话到期时清空用户资料，首次导航中的跳转由路由守卫处理。
installSessionRefresh(() => {
  useAuth().user = null
  if (router.currentRoute.value.matched.length) void router.replace('/login')
})

app.use(router)
app.mount('#app')
