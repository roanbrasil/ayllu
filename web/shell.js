function applyTheme(mode){
 document.documentElement.dataset.theme=mode
 const toggle=document.getElementById('theme')
 if(toggle)toggle.textContent=mode==='dark'?'☀ Light':'☾ Dark'
}
applyTheme(localStorage.theme==='light'?'light':'dark')
document.addEventListener('DOMContentLoaded',()=>{
 applyTheme(document.documentElement.dataset.theme)
 document.getElementById('theme').onclick=()=>{
 const mode=document.documentElement.dataset.theme==='light'?'dark':'light'
 localStorage.theme=mode;applyTheme(mode)
 }
})
addEventListener('storage',e=>{if(e.key==='theme')applyTheme(e.newValue)})
