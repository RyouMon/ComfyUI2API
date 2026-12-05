import { useState } from 'react'
import { Check, ChevronsUpDown, Cpu, X } from 'lucide-react'
import { Button } from './ui/button'
import { Popover, PopoverContent, PopoverTrigger } from './ui/popover'
import { Command, CommandEmpty, CommandGroup, CommandInput, CommandItem, CommandList } from './ui/command'
import { cn } from '@/lib/utils'

type Provider = {id:string; name:string; model:string; enabled:boolean}
export function IRProviderSelect({value,providers,onChange}:{value:string[];providers:Provider[];onChange:(value:string[])=>void}) {
  const [open,setOpen]=useState(false)
  const toggle=(id:string)=>onChange(value.includes(id)?value.filter(x=>x!==id):[...value,id])
  return <div className="min-w-0 space-y-3">
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild><Button variant="outline" role="combobox" aria-label="用于 IR 的 LLM" aria-expanded={open} className="h-auto min-h-10 w-full min-w-0 justify-between gap-3 text-left font-normal"><span className="min-w-0 truncate">{value.length?`已选择 ${value.length} 个 LLM`:'选择一个或多个 LLM'}</span><ChevronsUpDown className="size-4 shrink-0 text-muted-foreground"/></Button></PopoverTrigger>
      <PopoverContent align="start" className="w-[var(--radix-popover-trigger-width)] max-w-[calc(100vw-2rem)] p-0">
        <Command><CommandInput placeholder="搜索名称或模型…"/><CommandList><CommandEmpty>没有匹配的 LLM</CommandEmpty><CommandGroup>{providers.map(p=><CommandItem key={p.id} value={p.id+' '+p.name+' '+p.model} disabled={!p.enabled} onSelect={()=>toggle(p.id)} aria-label={p.name+(value.includes(p.id)?'，已选择':'，未选择')} className="items-start gap-3 py-3"><Check className={cn('mt-0.5 size-4 shrink-0',value.includes(p.id)?'opacity-100':'opacity-0')}/><span className="min-w-0"><span className="block break-words">{p.name}{!p.enabled?'（已停用）':''}</span><span className="mt-1 block break-all text-xs text-muted-foreground">{p.model}</span></span></CommandItem>)}</CommandGroup></CommandList></Command>
      </PopoverContent>
    </Popover>
    {value.length>0&&<div className="divide-y rounded-lg border">{value.map((id,i)=>{const p=providers.find(p=>p.id===id);return <div key={id} className="flex min-w-0 items-center gap-2.5 p-3"><Cpu className="size-4 shrink-0 text-muted-foreground"/><span className="min-w-0 flex-1 truncate text-sm" title={p?.model}>{p?.name||id}</span>{i===0?<span className="shrink-0 rounded bg-muted px-2 py-1 text-xs text-muted-foreground">默认</span>:<Button type="button" variant="ghost" size="sm" onClick={()=>onChange([id,...value.filter(x=>x!==id)])}>设为默认</Button>}<Button type="button" variant="ghost" size="icon" className="size-9 shrink-0" aria-label={'移除 LLM '+(p?.name||id)} onClick={()=>toggle(id)}><X className="size-4"/></Button></div>})}</div>}
    <p className="text-xs leading-5 text-muted-foreground">每个 LLM 对应一个 API 模型。聊天里保留一个生成模型，发送前可选择 LLM。旧模型 ID 使用默认项。</p>
  </div>
}
