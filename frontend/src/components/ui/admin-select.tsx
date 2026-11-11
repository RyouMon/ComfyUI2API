import { Children, Fragment, isValidElement, type ReactNode, type SelectHTMLAttributes, type ChangeEvent } from 'react'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from './select'
import { cn } from '@/lib/utils'

// Keep form callbacks compatible while rendering the accessible shadcn Select.
// <option> children are data only: no native select/option is rendered.
export function AdminSelect({ value, children, onChange, className, disabled, id, ...props }: SelectHTMLAttributes<HTMLSelectElement>) {
  const options: {value:string; label:ReactNode; disabled?:boolean}[] = []
  const visit = (nodes: ReactNode) => Children.forEach(nodes, node => {
    if (!isValidElement<{value?:string|number; children?:ReactNode; disabled?:boolean}>(node)) return
    if (node.type === Fragment) return visit(node.props.children)
    const label = node.props.children
    options.push({value:String(node.props.value ?? label ?? ''),label,disabled:node.props.disabled})
  })
  visit(children)
  const selected = String(value ?? '')
  return <Select value={selected || '__empty__'} disabled={disabled} onValueChange={next => onChange?.({target:{value:next==='__empty__'?'':next},currentTarget:{value:next==='__empty__'?'':next}} as ChangeEvent<HTMLSelectElement>)}>
    <SelectTrigger id={id} aria-label={props['aria-label']} className={cn('w-full min-w-0 [&>span]:truncate',className)}><SelectValue placeholder="请选择" /></SelectTrigger>
    <SelectContent position="popper" className="max-w-[min(90vw,42rem)]">
      {!options.some(o=>o.value===selected) && selected && <SelectItem value={selected}>{selected}</SelectItem>}
      {options.map((o,i)=><SelectItem key={o.value+'-'+i} value={o.value||'__empty__'} disabled={o.disabled} className="break-all">{o.label}</SelectItem>)}
    </SelectContent>
  </Select>
}
