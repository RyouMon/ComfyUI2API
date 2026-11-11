import { createContext, useContext, useEffect, useState, type ReactNode } from 'react'
export type Theme = 'light' | 'dark' | 'system'
const key = 'comfyui2api:theme'
const valid = (v:unknown):v is Theme => v==='light'||v==='dark'||v==='system'
function stored():Theme {try {const v=localStorage.getItem(key);return valid(v)?v:'system'}catch{return 'system'}}
const ThemeContext=createContext<{theme:Theme;setTheme:(theme:Theme)=>void}>({theme:'system',setTheme:()=>{}})
export function ThemeProvider({children}:{children:ReactNode}) {
  const [theme,update]=useState<Theme>(stored)
  const setTheme=(next:Theme)=>{update(next);try{localStorage.setItem(key,next)}catch{/* The session can still change theme. */}}
  useEffect(()=>{
    const media=matchMedia('(prefers-color-scheme: dark)')
    const apply=()=>{const dark=theme==='dark'||(theme==='system'&&media.matches);document.documentElement.classList.toggle('dark',dark);document.documentElement.style.colorScheme=dark?'dark':'light'}
    apply();media.addEventListener('change',apply);return()=>media.removeEventListener('change',apply)
  },[theme])
  useEffect(()=>{const sync=(e:StorageEvent)=>{if(e.key===key)update(valid(e.newValue)?e.newValue:'system')};window.addEventListener('storage',sync);return()=>window.removeEventListener('storage',sync)},[])
  return <ThemeContext.Provider value={{theme,setTheme}}>{children}</ThemeContext.Provider>
}
export const useTheme=()=>useContext(ThemeContext)
