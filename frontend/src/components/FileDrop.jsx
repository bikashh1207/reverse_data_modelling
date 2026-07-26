import { useCallback, useRef, useState } from 'react'

/** Drag-and-drop file input that also works as a plain click-to-browse. */
export default function FileDrop({ accept, onFile, label, hint, disabled, busy }) {
  const [dragging, setDragging] = useState(false)
  const inputRef = useRef(null)

  const handle = useCallback(
    (file) => {
      if (file && !disabled) onFile(file)
    },
    [disabled, onFile],
  )

  return (
    <div
      onDragOver={(event) => {
        event.preventDefault()
        if (!disabled) setDragging(true)
      }}
      onDragLeave={() => setDragging(false)}
      onDrop={(event) => {
        event.preventDefault()
        setDragging(false)
        handle(event.dataTransfer.files?.[0])
      }}
      onClick={() => !disabled && inputRef.current?.click()}
      className={`flex cursor-pointer flex-col items-center justify-center rounded-lg border-2 border-dashed px-6 py-8 text-center transition-colors ${
        disabled
          ? 'cursor-not-allowed border-slate-200 bg-slate-50 opacity-60'
          : dragging
            ? 'border-slate-800 bg-slate-100'
            : 'border-slate-300 bg-white hover:border-slate-400 hover:bg-slate-50'
      }`}
    >
      <input
        ref={inputRef}
        type="file"
        accept={accept}
        className="hidden"
        disabled={disabled}
        onChange={(event) => {
          handle(event.target.files?.[0])
          // Reset so re-selecting the same file still fires a change event.
          event.target.value = ''
        }}
      />
      <p className="text-sm font-medium text-slate-700">{busy ? 'Uploading…' : label}</p>
      {hint && <p className="mt-1 text-xs text-slate-500">{hint}</p>}
    </div>
  )
}
