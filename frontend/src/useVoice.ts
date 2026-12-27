import { useRef, useState } from 'react'
import { hear } from './api'

// Browsers ship this under two names, and TypeScript does not know it yet.
interface Heard { transcript: string }
interface Recognition {
  lang: string
  interimResults: boolean
  maxAlternatives: number
  onresult: (event: { results: ArrayLike<ArrayLike<Heard> & { isFinal: boolean }> }) => void
  onend: () => void
  onerror: (event: { error: string }) => void
  start(): void
  stop(): void
}
type RecognitionClass = new () => Recognition
const browser = window as unknown as { SpeechRecognition?: RecognitionClass; webkitSpeechRecognition?: RecognitionClass }
const Recognizer = browser.SpeechRecognition ?? browser.webkitSpeechRecognition

export type Language = 'en-IN' | 'hi-IN'

const LONGEST = 30_000
const PAUSE = 1_600 // a gap this long after speaking means the person is done
const LOUD = 0.015

/**
 * Speaking to Genie and hearing it back.
 * With a speech model on the server (`chatId` given) we record and send the sound. Otherwise the browser listens.
 */
export function useVoice({ chatId, onPartial, onHeard, onProblem }: {
  chatId?: string
  onPartial: (text: string) => void
  onHeard: (text: string, maybe: string[]) => void
  onProblem: (text: string) => void
}) {
  const [state, setState] = useState<'idle' | 'listening' | 'reading'>('idle')
  const stopNow = useRef<() => void>(undefined)
  const canRecord = !!chatId && 'MediaRecorder' in window && !!navigator.mediaDevices

  function listen(language: Language) {
    speechSynthesis.cancel()
    // iPhones only allow a page to talk after it first did so during a tap, and the answer arrives much later.
    speechSynthesis.speak(new SpeechSynthesisUtterance(''))
    if (canRecord) void record(chatId)
    else if (Recognizer) recognise(Recognizer, language)
  }

  function recognise(Recognizer: RecognitionClass, language: Language) {
    const recognition = new Recognizer()
    recognition.lang = language
    recognition.interimResults = true
    recognition.maxAlternatives = 3
    recognition.onresult = ({ results }) => {
      const parts = Array.from(results, (r) => Array.from(r))
      const text = parts.map(([best]) => best.transcript.trim()).join(' ')
      if (!Array.from(results).every((r) => r.isFinal)) return onPartial(text)
      // Other guesses only make sense when the whole message came back as one piece.
      const others = parts.length === 1 ? parts[0].slice(1).map((r) => r.transcript.trim()) : []
      onHeard(text, others.filter((other) => other && other !== text))
    }
    recognition.onend = () => setState('idle')
    recognition.onerror = ({ error }) => {
      if (error === 'not-allowed') onProblem('Allow the microphone in your browser to speak to Genie.')
      else if (error !== 'no-speech' && error !== 'aborted') onProblem('Voice did not work this time. You can type instead.')
    }
    stopNow.current = () => recognition.stop()
    recognition.start()
    setState('listening')
  }

  async function record(chatId: string) {
    let sound: MediaStream
    try {
      sound = await navigator.mediaDevices.getUserMedia({ audio: { noiseSuppression: true, echoCancellation: true } })
    } catch {
      return onProblem('Allow the microphone in your browser to speak to Genie.')
    }
    const recorder = new MediaRecorder(sound)
    const pieces: Blob[] = []
    const meter = new AudioContext()
    const level = meter.createAnalyser()
    meter.createMediaStreamSource(sound).connect(level)
    const samples = new Float32Array(level.fftSize)
    const started = Date.now()
    let lastLoud = 0

    const watch = setInterval(() => {
      level.getFloatTimeDomainData(samples)
      if (Math.sqrt(samples.reduce((sum, s) => sum + s * s, 0) / samples.length) > LOUD) lastLoud = Date.now()
      const done = lastLoud ? Date.now() - lastLoud > PAUSE : Date.now() - started > 8_000
      if (done || Date.now() - started > LONGEST) stopNow.current?.()
    }, 100)

    recorder.ondataavailable = ({ data }) => pieces.push(data)
    recorder.onstop = async () => {
      setState('reading')
      try {
        const text = await hear(chatId, new Blob(pieces, { type: recorder.mimeType }))
        if (text) onHeard(text, [])
        else onProblem('Genie did not hear anything. Try again a little closer to the microphone.')
      } catch (error) {
        onProblem((error as Error).message)
      }
      setState('idle')
    }
    stopNow.current = () => {
      stopNow.current = undefined
      clearInterval(watch)
      recorder.stop()
      sound.getTracks().forEach((track) => track.stop())
      void meter.close()
    }
    recorder.start()
    setState('listening')
  }

  function speak(text: string) {
    const words = new SpeechSynthesisUtterance(text.replace(/\*\*|^[-•*] /gm, '').replace(/₹\s?/g, 'rupees '))
    words.lang = /[\u0900-\u097F]/.test(text) ? 'hi-IN' : 'en-IN'
    speechSynthesis.speak(words)
  }

  return { supported: canRecord || !!Recognizer, asksLanguage: !canRecord, state, listen, stop: () => stopNow.current?.(), speak }
}
