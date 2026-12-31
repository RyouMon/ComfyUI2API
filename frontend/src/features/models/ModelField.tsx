export const fieldClass = 'h-10 w-full min-w-0 rounded-lg border bg-background px-3 text-base md:text-sm'

export function Field({ label, children }: { label: React.ReactNode; children: React.ReactNode }) {
  return (
    <div className="flex min-w-0 flex-col gap-2 text-sm">
      <span className="font-medium">{label}</span>
      {children}
    </div>
  )
}
