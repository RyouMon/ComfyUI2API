import { Laptop, Moon, Sun } from 'lucide-react'
import { useTheme, type Theme } from './theme-provider'
import { Button } from './ui/button'
import { DropdownMenu, DropdownMenuContent, DropdownMenuLabel, DropdownMenuRadioGroup, DropdownMenuRadioItem, DropdownMenuSeparator, DropdownMenuTrigger } from './ui/dropdown-menu'
export function ThemeToggle(){
 const {theme,setTheme}=useTheme();const Icon=theme==='system'?Laptop:theme==='dark'?Moon:Sun
 return <DropdownMenu><DropdownMenuTrigger asChild><Button variant="ghost" size="icon" aria-label="切换主题" title="切换主题"><Icon className="size-4"/></Button></DropdownMenuTrigger><DropdownMenuContent align="end"><DropdownMenuLabel>外观</DropdownMenuLabel><DropdownMenuSeparator/><DropdownMenuRadioGroup value={theme} onValueChange={v=>setTheme(v as Theme)}><DropdownMenuRadioItem value="light"><Sun className="mr-2 size-4"/>明亮</DropdownMenuRadioItem><DropdownMenuRadioItem value="dark"><Moon className="mr-2 size-4"/>暗黑</DropdownMenuRadioItem><DropdownMenuRadioItem value="system"><Laptop className="mr-2 size-4"/>跟随系统</DropdownMenuRadioItem></DropdownMenuRadioGroup></DropdownMenuContent></DropdownMenu>
}
