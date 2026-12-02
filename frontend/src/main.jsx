import React, { useEffect, useRef, useState } from 'react'
import { createRoot } from 'react-dom/client'
import {
  Activity, ArrowDownToLine, ArrowUpRight, Check, ChevronRight, CircleHelp,
  Clock3, Crosshair, Film, Layers3, Play, ScanLine, UploadCloud, Waves, X,
} from 'lucide-react'
import './styles.css'

const ACTIVE = new Set(['queued', 'processing'])
const EXTENSIONS = /\.(mp4|mov|avi|mkv|webm|m4v)$/i
const apiBase = (import.meta.env.VITE_API_BASE_URL ?? '').trim().replace(/\/+$/, '')
const apiUrl = (path) => `${apiBase}${path}`
const media = (job, kind) => apiUrl(`/api/jobs/${job.id}/media/${kind}`)

async function api(path, options) {
  const response = await fetch(apiUrl(path), options)
  const value = await response.json().catch(() => ({}))
  if (!response.ok) throw new Error(typeof value.detail === 'string' ? value.detail : 'The request could not be completed.')
  return value
}

function useHealth() {
  const [health, setHealth] = useState({ status: 'loading' })
  useEffect(() => {
    let cancelled = false
    async function check() {
      try {
        const value = await api('/api/health', { cache: 'no-store' })
        if (!cancelled) setHealth(value)
      } catch {
        if (!cancelled) setHealth({ status: 'error', message: 'Unable to connect to the analysis service.' })
      }
    }
    check()
    const timer = setInterval(check, 2500)
    return () => { cancelled = true; clearInterval(timer) }
  }, [])
  return health
}

function Status({ health }) {
  const labels = { ready: 'Model ready', loading: 'Loading model', error: 'Model unavailable' }
  return <div className={`status-pill ${health.status}`} role="status" title={health.message}>
    <span />{labels[health.status]}
  </div>
}

function VideoPanel({ title, subtitle, source, output, playerRef }) {
  const Icon = output ? ScanLine : Film
  return <article className="video-panel">
    <div className="video-heading">
      <div className="video-icon"><Icon size={19} /></div>
      <div><h3>{title}</h3><p>{subtitle}</p></div>
    </div>
    <div className={`video-stage ${source ? 'has-video' : ''}`}>
      {source ? <video ref={playerRef} controls muted playsInline preload="metadata" src={source} aria-label={title} /> :
        <div className="placeholder"><Icon size={24} strokeWidth={1.5} /><span>{output ? 'Your result will appear here' : 'Select a clip to preview it'}</span></div>}
    </div>
  </article>
}

function App() {
  const health = useHealth()
  const [file, setFile] = useState(null)
  const [isSample, setIsSample] = useState(false)
  const [preview, setPreview] = useState(null)
  const [confidence, setConfidence] = useState(25)
  const [job, setJob] = useState(null)
  const [submitting, setSubmitting] = useState(false)
  const [dragging, setDragging] = useState(false)
  const [error, setError] = useState('')
  const [connectionIssue, setConnectionIssue] = useState(false)
  const [showHelp, setShowHelp] = useState(false)
  const fileInput = useRef(null)
  const originalPlayer = useRef(null)
  const resultPlayer = useRef(null)
  const busy = submitting || ACTIVE.has(job?.status)
  const complete = job?.status === 'complete'
  const summary = complete ? job.summary : null
  const maxSize = health.max_upload_mb ?? 100
  const maxDuration = health.max_duration_seconds ?? 120

  useEffect(() => {
    if (!file) { setPreview(null); return }
    const url = URL.createObjectURL(file)
    setPreview(url)
    return () => URL.revokeObjectURL(url)
  }, [file])

  useEffect(() => {
    if (!job?.id || !ACTIVE.has(job.status)) return
    let cancelled = false
    let timer
    const poll = async () => {
      try {
        const value = await api(`/api/jobs/${job.id}`, { cache: 'no-store' })
        if (cancelled) return
        setConnectionIssue(false)
        setJob(value)
        if (!ACTIVE.has(value.status)) return
      } catch {
        if (cancelled) return
        setConnectionIssue(true)
      }
      timer = setTimeout(poll, 600)
    }
    timer = setTimeout(poll, 450)
    return () => { cancelled = true; clearTimeout(timer) }
  }, [job?.id, job?.status])

  function selectFile(selected) {
    if (!selected || busy) return
    if (!EXTENSIONS.test(selected.name)) {
      setError('Choose an MP4, MOV, AVI, MKV, WebM or M4V video.')
      return
    }
    if (!selected.size || selected.size > maxSize * 1024 * 1024) {
      setError(selected.size ? `Choose a video that is ${maxSize} MB or smaller.` : 'This video file is empty.')
      return
    }
    setFile(selected)
    setIsSample(false)
    setJob(null)
    setError('')
  }

  async function run(event) {
    event.preventDefault()
    if ((!file && !isSample) || busy || health.status !== 'ready') return
    const data = new FormData()
    data.append('confidence', String(confidence / 100))
    if (!isSample) data.append('file', file)
    setSubmitting(true)
    setJob(null)
    setError('')
    setConnectionIssue(false)
    try {
      setJob(await api(isSample ? '/api/jobs/sample' : '/api/jobs', { method: 'POST', body: data }))
    } catch (issue) {
      setError(issue.message)
    } finally {
      setSubmitting(false)
    }
  }

  function playTogether() {
    const a = originalPlayer.current
    const b = resultPlayer.current
    if (!a || !b) return
    if (!a.paused || !b.paused) {
      a.pause()
      b.pause()
      return
    }
    a.currentTime = 0
    b.currentTime = 0
    Promise.all([a.play(), b.play()]).catch(() => { a.pause(); b.pause() })
  }

  const source = complete ? media(job, 'original') : isSample ? apiUrl('/api/sample') : preview
  const percent = job?.frames_total ? Math.min(100, Math.round(100 * job.frames_processed / job.frames_total)) : null
  const filename = file?.name ?? (isSample ? 'Flood demo.mp4' : '')
  const errorText = error || job?.error || (health.status === 'error' ? health.message : '')
  const formats = `MP4, MOV, AVI, MKV, WebM or M4V · Up to ${maxSize} MB / ${maxDuration}s`

  return <>
    <header className="header">
      <div className="shell header-inner">
        <div className="brand"><div className="brand-icon"><Waves size={24} strokeWidth={2.1} /></div><strong>Flood<span>Watch</span></strong><span className="brand-divider" /><span className="brand-context">Rescue FYP</span></div>
        <Status health={health} />
      </div>
    </header>

    <main className="shell">
      <section className="hero">
        <div className="hero-content">
          <div className="hero-kicker"><Crosshair size={16} /> YOLO26N VIDEO ANALYSIS</div>
          <h1>Find people in<br />flood footage<span>.</span></h1>
          <p>Upload a recorded clip, run the model, and review the detections alongside the original video.</p>
          <a className="hero-link" href="#analysis">Start an analysis <ArrowUpRight size={16} /></a>
        </div>
      </section>

      <section className="section" id="analysis">
        <div className="section-heading"><h2>Video analysis</h2><button className="text-button" type="button" aria-expanded={showHelp} onClick={() => setShowHelp(!showHelp)}><CircleHelp size={16} /> How it works</button></div>
        {showHelp && <p className="help">Choose a recorded clip or load the sample, then select <strong>Detect people</strong>. A higher confidence setting shows fewer low-score boxes. Check the original footage when reviewing detections.</p>}
        <form className="controls-grid" onSubmit={run}>
          <div className="control-card source-card">
            <div className="control-title"><Film size={19} /><h3>Source video</h3></div>
            <input className="file-input" ref={fileInput} type="file" accept="video/*,.mkv,.avi,.m4v" onChange={(event) => { selectFile(event.target.files?.[0]); event.target.value = '' }} />
            <div className={`drop-zone ${dragging ? 'dragging' : ''}`}
              onDragOver={(event) => { event.preventDefault(); if (!busy) setDragging(true) }}
              onDragLeave={() => setDragging(false)}
              onDrop={(event) => { event.preventDefault(); setDragging(false); selectFile(event.dataTransfer.files?.[0]) }}>
              <button className="drop-button" type="button" disabled={busy} onClick={() => fileInput.current?.click()}>
                <span className="upload-icon"><UploadCloud size={23} /></span>
                <span className="file-description"><strong>{filename || 'Drop a video or browse'}</strong>
                  <small>{file ? `${(file.size / 1024**2).toFixed(1)} MB · Click to replace` : isSample ? 'Sample clip assembled from an illustrative image' : formats}</small>
                </span>
              </button>
              {filename && <button type="button" disabled={busy} className="icon-button clear" aria-label="Remove selected video" onClick={() => { setFile(null); setIsSample(false); setJob(null); setError('') }}><X size={17} /></button>}
            </div>
            <button className="sample-button" type="button" disabled={busy || !health.sample_available} onClick={() => { setFile(null); setIsSample(true); setJob(null); setError('') }}>
              <Play size={14} /> Load sample clip <ChevronRight size={15} />
            </button>
          </div>
          <div className="control-card settings">
            <div className="control-title"><Crosshair size={19} /><h3>Detection settings</h3></div>
            <label className="slider-label" htmlFor="confidence">Minimum confidence <output htmlFor="confidence">{confidence}%</output></label>
            <input id="confidence" type="range" min={10} max={80} value={confidence} disabled={busy} onChange={(event) => setConfidence(Number(event.target.value))} style={{ '--fill': `${(confidence - 10) / 0.7}%` }} />
            <p>Raise this to hide lower-confidence boxes.</p>
            <button className="primary-button" type="submit" disabled={busy || !filename || health.status !== 'ready'}><ScanLine size={18} /> {busy ? 'Analyzing video…' : 'Detect people'}</button>
          </div>
        </form>
        {errorText && <p className="error" role="alert"><CircleHelp size={17} />{errorText}</p>}
        {(busy || complete) && <div className="progress-panel" aria-live="polite">
          <div className="progress-label">{complete ? <Check size={18} /> : <Activity size={18} />}
            <strong>{connectionIssue ? 'Reconnecting to analysis…' : job?.stage || 'Uploading video'}</strong>
            <span>{complete ? `${summary.processing_seconds.toFixed(1)}s processing time` : percent === null ? '' : `${percent}%`}</span>
          </div>
          {busy && <progress value={percent ?? undefined} max="100" aria-label="Analysis progress" />}
        </div>}
      </section>

      <section className="section review">
        <div className="section-heading"><h2>Review footage</h2>
          {complete && <div className="review-actions"><button className="secondary-button" type="button" onClick={playTogether}><Play size={16} /> Play both</button>
          <a className="secondary-button" href={`${media(job, 'annotated')}?download=true`}><ArrowDownToLine size={16} /> Download result</a></div>}
        </div>
        <div className="review-grid">
          <VideoPanel title="Original video" subtitle="Source footage" source={source} playerRef={originalPlayer} />
          <VideoPanel title="Detection result" subtitle="Boxes and confidence scores" source={complete ? media(job, 'annotated') : null} playerRef={resultPlayer} output />
        </div>
        {summary && <div className="summary" aria-label="Analysis summary">
          <div><Layers3 size={17} /><span>Frames checked</span><strong>{summary.frames.toLocaleString()}</strong></div>
          <div><Film size={17} /><span>Frames with detections</span><strong>{summary.frames_with_detections.toLocaleString()}</strong></div>
          <div title="The same person can appear in multiple frames"><ScanLine size={17} /><span>Detections across frames</span><strong>{summary.detections.toLocaleString()}</strong></div>
          <div><Clock3 size={17} /><span>Clip duration</span><strong>{summary.duration_seconds.toFixed(1)}s</strong></div>
        </div>}
        {summary && <p className="review-note">{summary.detections === 0 ? `No detections at the ${Math.round(job.confidence * 100)}% confidence setting.` : 'A person can appear in multiple frames.'} Review the original footage to confirm the result.</p>}
      </section>
    </main>
    <footer className="shell footer"><span>FloodWatch · Rescue FYP</span><span>Local video analysis</span></footer>
  </>
}

createRoot(document.getElementById('root')).render(<App />)
