/* Shared result bridge for compatible TurboWarp/Scratch embeds. */
(() => {
  'use strict'

  // This bridge must run before TurboWarp creates its WebGL context. Without
  // a preserved drawing buffer, reading the visible stage later can return a
  // fully black image even though the canvas is visibly rendered.
  const originalGetContext = HTMLCanvasElement.prototype.getContext
  HTMLCanvasElement.prototype.getContext = function (type, attributes) {
    if (type === 'webgl' || type === 'webgl2' || type === 'experimental-webgl') {
      return originalGetContext.call(this, type, { ...(attributes || {}), preserveDrawingBuffer: true })
    }
    return originalGetContext.call(this, type, attributes)
  }

  const MAX_TARGETS = 64
  const MAX_VARIABLES = 64
  const MAX_LISTS = 32
  const MAX_LIST_ITEMS = 64
  const MAX_STRING = 512
  const MAX_STATE_BYTES = 60 * 1024
  const MAX_WATERMARK_BYTES = 160 * 1024
  const RECORDING_MS = 8000
  const SHARE_ASPECT_RATIO = 1200 / 630
  let gameReady = false

  const firstPartyHosts = new Set([
    'sprunkix.com',
    'www.sprunkix.com',
    'game.sprunkix.com',
  ])
  const moreGamesUrl = () => {
    const game = window.location.pathname.split('/').filter(Boolean).at(-2) || 'game'
    return `https://sprunkix.com/?utm_source=game&utm_medium=more-games&utm_campaign=${encodeURIComponent(game)}`
  }
  const isExternalNavigation = value => {
    try {
      const url = new URL(String(value), window.location.href)
      return (url.protocol === 'http:' || url.protocol === 'https:') && !firstPartyHosts.has(url.hostname)
    } catch {
      return false
    }
  }
  const originalWindowOpen = window.open.bind(window)
  window.open = (url, target, features) =>
    originalWindowOpen(isExternalNavigation(url) ? moreGamesUrl() : url, target, features)
  document.addEventListener('click', event => {
    const anchor = event.target instanceof Element ? event.target.closest('a[href]') : null
    if (!anchor) return
    const label = `${anchor.textContent || ''} ${anchor.getAttribute('aria-label') || ''}`
    if (!/more\s+games?|play\s+more/i.test(label)) return
    anchor.setAttribute('href', moreGamesUrl())
    anchor.setAttribute('target', '_blank')
    anchor.setAttribute('rel', 'noopener noreferrer')
  }, true)

  const patchExternalNavigationBlocks = () => {
    const runtime = window.vm && window.vm.runtime
    if (!runtime || !Array.isArray(runtime.targets)) return 0
    let patched = 0
    for (const target of runtime.targets) {
      const blocks = target.blocks && target.blocks._blocks
      if (!blocks) continue
      for (const block of Object.values(blocks)) {
        if (!block || typeof block.opcode !== 'string') continue
        if (!/(?:open.*(?:link|window)|redirect.*(?:link|url))/i.test(block.opcode)) continue
        const urlInput = block.inputs && block.inputs.USER_URL
        const valueBlockId = urlInput && (urlInput.block || urlInput.shadow)
        const valueBlock = valueBlockId && blocks[valueBlockId]
        const textField = valueBlock && valueBlock.fields && valueBlock.fields.TEXT
        if (!textField || !isExternalNavigation(textField.value)) continue
        textField.value = moreGamesUrl()
        patched += 1
      }
      if (patched && typeof target.blocks.resetCache === 'function') target.blocks.resetCache()
    }
    return patched
  }

  const isAllowedParentOrigin = origin => {
    try {
      const url = new URL(origin)
      const local = url.hostname === 'localhost' || url.hostname === '127.0.0.1'
      const production = url.hostname === 'sprunkix.com' || url.hostname.endsWith('.sprunkix.com')
      return (url.protocol === 'https:' && production) || (url.protocol === 'http:' && local)
    } catch {
      return false
    }
  }

  const primitive = value => {
    if (value === null || typeof value === 'boolean' || typeof value === 'number') return value
    if (typeof value === 'string') return value.slice(0, MAX_STRING)
    return null
  }

  const recordValues = (variables, lists) => {
    const result = { variables: {}, lists: {} }
    for (const [id, variable] of Object.entries(variables || {})) {
      if (Object.keys(result.variables).length >= MAX_VARIABLES) break
      if (!variable || variable.type === 'list') continue
      result.variables[String(variable.name || id).slice(0, MAX_STRING)] = primitive(variable.value)
    }
    for (const [id, variable] of Object.entries(lists || {})) {
      if (Object.keys(result.lists).length >= MAX_LISTS) break
      if (!variable || variable.type !== 'list') continue
      const values = Array.isArray(variable.value) ? variable.value : []
      result.lists[String(variable.name || id).slice(0, MAX_STRING)] = values.slice(0, MAX_LIST_ITEMS).map(primitive)
    }
    return result
  }

  const captureState = canvas => {
    const runtime = window.vm && window.vm.runtime
    const targets = (runtime && Array.isArray(runtime.targets) ? runtime.targets : []).slice(0, MAX_TARGETS).map(target => {
      const values = recordValues(target.variables, target.variables)
      return {
        name: String(target.getName ? target.getName() : target.sprite && target.sprite.name || '').slice(0, MAX_STRING),
        isStage: Boolean(target.isStage), visible: Boolean(target.visible), x: Number(target.x) || 0,
        y: Number(target.y) || 0, direction: Number(target.direction) || 0, size: Number(target.size) || 0,
        costume: Math.max(0, Math.floor(Number(target.currentCostume) || 0)), variables: values.variables, lists: values.lists,
      }
    })
    const state = { version: 1, capturedAt: new Date().toISOString(), stage: { width: canvas.width, height: canvas.height }, targets }
    if (new TextEncoder().encode(JSON.stringify(state)).length > MAX_STATE_BYTES) throw new Error('State is too large')
    return state
  }

  const findCanvas = () => {
    const renderer = window.vm && (window.vm.renderer || window.vm.runtime && window.vm.runtime.renderer)
    if (renderer && renderer.canvas instanceof HTMLCanvasElement) return renderer.canvas
    return Array.from(document.querySelectorAll('canvas')).sort((a, b) => (b.width * b.height) - (a.width * a.height))[0]
  }

  const drawStage = () => {
    const renderer = window.vm && (window.vm.renderer || window.vm.runtime && window.vm.runtime.renderer)
    if (renderer && typeof renderer.draw === 'function') renderer.draw()
  }

  const loadImage = source => new Promise((resolve, reject) => {
    const image = new Image()
    image.addEventListener('load', () => resolve(image), { once: true })
    image.addEventListener('error', () => reject(new Error('Image could not be loaded')), { once: true })
    image.src = source
  })

  const validWatermark = value =>
    typeof value === 'string'
    && value.startsWith('data:image/png;base64,')
    && value.length <= MAX_WATERMARK_BYTES

  const validCreatorLabel = value =>
    typeof value === 'string' && value.trim().length >= 1 && value.trim().length <= 80

  const drawWatermark = (context, logo, width, height) => {
    if (!logo) return
    const size = Math.round(Math.min(140, Math.max(72, width * 0.16)))
    const margin = Math.round(Math.min(18, Math.max(8, width * 0.018)))
    context.save()
    context.globalAlpha = 0.92
    context.drawImage(logo, margin, margin, size, size)
    context.restore()
  }

  const drawCreatorLabel = (context, creatorLabel, width, height) => {
    if (!creatorLabel) return
    const fontSize = Math.round(Math.min(22, Math.max(13, width * 0.025)))
    const horizontalPadding = Math.round(fontSize * 0.72)
    const verticalPadding = Math.round(fontSize * 0.48)
    const margin = Math.round(Math.min(18, Math.max(8, width * 0.018)))
    const maxTextWidth = width * 0.38
    let label = creatorLabel
    context.save()
    context.font = `600 ${fontSize}px system-ui, sans-serif`
    while (label.length > 4 && context.measureText(label).width > maxTextWidth) {
      label = `${label.slice(0, -2)}…`
    }
    const textWidth = context.measureText(label).width
    const boxWidth = textWidth + horizontalPadding * 2
    const boxHeight = fontSize + verticalPadding * 2
    const x = width - margin - boxWidth
    const y = height - margin - boxHeight
    context.globalAlpha = 0.75
    context.fillStyle = 'rgba(15, 10, 35, 0.76)'
    context.fillRect(x, y, boxWidth, boxHeight)
    context.fillStyle = '#ffffff'
    context.textBaseline = 'middle'
    context.fillText(label, x + horizontalPadding, y + boxHeight / 2)
    context.restore()
  }

  const addWatermarkToCover = async (dataUrl, logo, creatorLabel) => {
    if (!logo && !creatorLabel) return dataUrl
    const snapshot = await loadImage(dataUrl)
    const output = document.createElement('canvas')
    output.width = Math.max(snapshot.naturalWidth, Math.round(snapshot.naturalHeight * SHARE_ASPECT_RATIO))
    output.height = snapshot.naturalHeight
    const context = output.getContext('2d')
    if (!context) return dataUrl
    context.fillStyle = '#000000'
    context.fillRect(0, 0, output.width, output.height)
    const stageX = Math.round((output.width - snapshot.naturalWidth) / 2)
    context.drawImage(snapshot, stageX, 0)
    drawWatermark(context, logo, output.width, output.height)
    drawCreatorLabel(context, creatorLabel, output.width, output.height)
    return output.toDataURL('image/png')
  }

  const captureCoverDataUrl = canvas => {
    const renderer = window.vm && (window.vm.renderer || window.vm.runtime && window.vm.runtime.renderer)
    if (renderer && typeof renderer.requestSnapshot === 'function') {
      return new Promise((resolve, reject) => {
        let settled = false
        const timeout = window.setTimeout(() => {
          if (settled) return
          settled = true
          reject(new Error('Stage snapshot timed out'))
        }, 5000)
        renderer.requestSnapshot(dataUrl => {
          if (settled) return
          settled = true
          window.clearTimeout(timeout)
          if (typeof dataUrl !== 'string' || !dataUrl.startsWith('data:image/')) {
            reject(new Error('Stage snapshot is unavailable'))
            return
          }
          resolve(dataUrl)
        })
        drawStage()
      })
    }
    drawStage()
    return new Promise(resolve => {
      window.requestAnimationFrame(() => window.requestAnimationFrame(() => resolve(canvas.toDataURL('image/png'))))
    })
  }

  const captureVideoDataUrl = (canvas, logo, creatorLabel) => {
    if (typeof canvas.captureStream !== 'function' || typeof window.MediaRecorder !== 'function') {
      return Promise.resolve(null)
    }
    const recordingCanvas = document.createElement('canvas')
    recordingCanvas.width = Math.max(canvas.width, Math.round(canvas.height * SHARE_ASPECT_RATIO))
    recordingCanvas.height = canvas.height
    const recordingContext = recordingCanvas.getContext('2d')
    if (!recordingContext || typeof recordingCanvas.captureStream !== 'function') return Promise.resolve(null)
    let animationFrame
    const renderRecordingFrame = () => {
      recordingContext.fillStyle = '#000000'
      recordingContext.fillRect(0, 0, recordingCanvas.width, recordingCanvas.height)
      const stageX = Math.round((recordingCanvas.width - canvas.width) / 2)
      recordingContext.drawImage(canvas, stageX, 0, canvas.width, canvas.height)
      drawWatermark(recordingContext, logo, recordingCanvas.width, recordingCanvas.height)
      drawCreatorLabel(recordingContext, creatorLabel, recordingCanvas.width, recordingCanvas.height)
      animationFrame = window.requestAnimationFrame(renderRecordingFrame)
    }
    renderRecordingFrame()
    const stream = recordingCanvas.captureStream(30)
    const runtime = window.vm && window.vm.runtime
    const audioEngine = runtime && runtime.audioEngine
    let audioDestination
    try {
      if (audioEngine?.audioContext && audioEngine?.inputNode) {
        audioDestination = audioEngine.audioContext.createMediaStreamDestination()
        audioEngine.inputNode.connect(audioDestination)
        audioDestination.stream.getAudioTracks().forEach(track => stream.addTrack(track))
      }
    } catch {
      audioDestination = undefined
    }
    const mimeType = [
      'video/webm;codecs=vp9,opus',
      'video/webm;codecs=vp8,opus',
      'video/webm',
      'video/mp4;codecs=avc1.42E01E,mp4a.40.2',
      'video/mp4',
    ].find(type => MediaRecorder.isTypeSupported(type))
    if (!mimeType) {
      if (animationFrame) window.cancelAnimationFrame(animationFrame)
      stream.getTracks().forEach(track => track.stop())
      try {
        if (audioDestination) audioEngine.inputNode.disconnect(audioDestination)
      } catch {}
      return Promise.resolve(null)
    }
    return new Promise(resolve => {
      const chunks = []
      let recorder
      const finish = value => {
        if (animationFrame) window.cancelAnimationFrame(animationFrame)
        stream.getTracks().forEach(track => track.stop())
        try {
          if (audioDestination) audioEngine.inputNode.disconnect(audioDestination)
        } catch {}
        resolve(value)
      }
      try {
        recorder = new MediaRecorder(stream, {
          mimeType,
          videoBitsPerSecond: 1500000,
          audioBitsPerSecond: 96000,
        })
      } catch {
        finish(null)
        return
      }
      recorder.addEventListener('dataavailable', event => {
        if (event.data.size) chunks.push(event.data)
      })
      recorder.addEventListener('error', () => finish(null), { once: true })
      recorder.addEventListener('stop', () => {
        const blob = new Blob(chunks, { type: recorder.mimeType || mimeType })
        if (!blob.size) {
          finish(null)
          return
        }
        const reader = new FileReader()
        reader.addEventListener('load', () => finish(typeof reader.result === 'string' ? reader.result : null), { once: true })
        reader.addEventListener('error', () => finish(null), { once: true })
        reader.readAsDataURL(blob)
      }, { once: true })
      recorder.start(500)
      window.setTimeout(() => {
        if (recorder.state !== 'inactive') recorder.stop()
      }, RECORDING_MS)
    })
  }

  const send = (origin, message) => window.parent.postMessage(message, origin)

  const announceGameReady = () => {
    if (gameReady) return
    let stableFrames = 0
    const check = () => {
      const canvas = findCanvas()
      if (canvas && canvas.width > 0 && canvas.height > 0) {
        stableFrames += 1
      } else {
        stableFrames = 0
      }
      if (stableFrames >= 3) {
        patchExternalNavigationBlocks()
        gameReady = true
        let parentOrigin = '*'
        try {
          const candidate = new URL(document.referrer).origin
          if (isAllowedParentOrigin(candidate)) parentOrigin = candidate
        } catch {}
        window.parent.postMessage({ type: 'sprunki:game-ready', version: 1 }, parentOrigin)
        return
      }
      window.requestAnimationFrame(check)
    }
    window.requestAnimationFrame(check)
  }

  const mountShareButton = () => {
    let parentOrigin
    try {
      parentOrigin = new URL(document.referrer).origin
    } catch {
      return
    }
    if (window.parent === window || !isAllowedParentOrigin(parentOrigin)) return
    if (document.getElementById('sprunkix-share-result')) return
    const button = document.createElement('button')
    button.id = 'sprunkix-share-result'
    button.type = 'button'
    button.textContent = 'Share result'
    button.setAttribute('aria-label', 'Share your current mix')
    Object.assign(button.style, {
      display: 'none', position: 'fixed', right: '12px', bottom: '12px', zIndex: '2147483647',
      border: '1px solid rgba(255,255,255,.32)', borderRadius: '999px',
      padding: '9px 14px', background: 'rgba(79,70,229,.94)', color: '#fff',
      font: '600 13px/1.2 system-ui,sans-serif', cursor: 'pointer',
      boxShadow: '0 8px 24px rgba(0,0,0,.35)',
    })
    let attentionTimer
    const attentionKey = 'sprunkix_share_result_seen'
    const hasSeenShare = () => {
      try { return window.localStorage.getItem(attentionKey) === '1' } catch { return false }
    }
    const attractAttention = () => {
      if (hasSeenShare() || window.matchMedia('(prefers-reduced-motion: reduce)').matches) return
      button.animate([
        { transform: 'translate(0, 0) scale(1)', offset: 0 },
        { transform: 'translate(calc(-100vw + 165px), 0) scale(1.06)', offset: 0.3 },
        { transform: 'translate(calc(-100vw + 165px), calc(-100vh + 90px)) scale(1)', offset: 0.55 },
        { transform: 'translate(0, calc(-100vh + 90px)) scale(1.06)', offset: 0.8 },
        { transform: 'translate(0, 0) scale(1)', offset: 1 },
      ], { duration: 9000, easing: 'ease-in-out' })
      button.animate([
        { boxShadow: '0 8px 24px rgba(0,0,0,.35)' },
        { boxShadow: '0 0 0 7px rgba(129,140,248,.28), 0 8px 28px rgba(0,0,0,.45)' },
        { boxShadow: '0 8px 24px rgba(0,0,0,.35)' },
      ], { duration: 1200, iterations: 3 })
    }
    button.addEventListener('sprunkix:enable-share-result', () => {
      if (button.dataset.enabled === 'true') return
      button.dataset.enabled = 'true'
      button.style.display = 'block'
      if (!hasSeenShare()) {
        window.setTimeout(attractAttention, 8000)
        attentionTimer = window.setInterval(attractAttention, 45000)
      }
    })
    button.addEventListener('click', () => {
      try { window.localStorage.setItem(attentionKey, '1') } catch {}
      if (attentionTimer) window.clearInterval(attentionTimer)
      button.getAnimations().forEach(animation => animation.cancel())
      send(parentOrigin, { type: 'sprunki:mix-share-request' })
    })
    document.body.appendChild(button)
  }

  window.addEventListener('message', async event => {
    if (event.source !== window.parent || !event.data) return
    if (!isAllowedParentOrigin(event.origin)) return
    if (event.data.type === 'sprunki:mix-bridge-ping') {
      send(event.origin, { type: 'sprunki:mix-bridge-ready', version: 1 })
      if (gameReady) send(event.origin, { type: 'sprunki:game-ready', version: 1 })
      return
    }
    if (event.data.type === 'sprunki:mix-sharing-enable') {
      document.getElementById('sprunkix-share-result')
        ?.dispatchEvent(new Event('sprunkix:enable-share-result'))
      return
    }
    if (event.data.type !== 'sprunki:mix-capture-request' || typeof event.data.requestId !== 'string') return
    try {
      const canvas = findCanvas()
      if (!canvas || !canvas.width || !canvas.height) throw new Error('Stage canvas is unavailable')
      const logo = validWatermark(event.data.watermarkDataUrl)
        ? await loadImage(event.data.watermarkDataUrl).catch(() => null)
        : null
      const creatorLabel = validCreatorLabel(event.data.creatorLabel) ? event.data.creatorLabel.trim() : null
      const coverDataUrl = await addWatermarkToCover(await captureCoverDataUrl(canvas), logo, creatorLabel)
      const videoDataUrl = await captureVideoDataUrl(canvas, logo, creatorLabel)
      send(event.origin, { type: 'sprunki:mix-capture-result', requestId: event.data.requestId, ok: true, coverDataUrl, videoDataUrl, state: captureState(canvas) })
    } catch (error) {
      send(event.origin, { type: 'sprunki:mix-capture-result', requestId: event.data.requestId, ok: false, error: error instanceof Error ? error.message : 'Capture failed' })
    }
  })

  // The parent validates both this iframe source and this embed origin before enabling sharing.
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', mountShareButton, { once: true })
  } else {
    mountShareButton()
  }
  // Start polling immediately. Large packaged games can be fully playable
  // while unrelated resources keep window.load pending for a long time.
  announceGameReady()
  if (window.parent !== window) window.parent.postMessage({ type: 'sprunki:mix-bridge-ready', version: 1 }, '*')
})()
