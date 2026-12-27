import { useRef, useState } from 'react'

// Browsers ship this under two names, and TypeScript does not know it yet.
interface Recognition {
  lang: string
  interimResults: boolean
  onresult: (event: { results: ArrayLike<ArrayLike<{ transcript: string }> & { isFinal: boolean }> }) => void
  onend: () => void
  onerror: (event: { error: string }) => void
  start(): void
  stop(): void
}
type RecognitionClass = new () => Recognition
const browser = window as unknown as { SpeechRecognition?: RecognitionClass; webkitSpeechRecognition?: RecognitionClass }
const Recognizer = browser.SpeechRecognition ?? browser.webkitSpeechRecognition

export type Language = 'en-IN' | 'hi-IN'

/** Speaking to Genie and hearing it back, using the browser's own speech tools. */
export function useVoice(onHeard: (text: string, final: boolean) => void, onProblem: (text: string) => void) {
  const [listening, setListening] = useState(false)
  const current = useRef<Recognition>(null)

  function listen(language: Language) {
    if (!Recognizer) return
    speechSynthesis.cancel()
    const recognition = new Recognizer()
    recognition.lang = language
    recognition.interimResults = true
    recognition.onresult = ({ results }) => {
      const parts = Array.from(results)
      onHeard(parts.map((r) => r[0].transcript).join(''), parts.every((r) => r.isFinal))
    }
    recognition.onend = () => setListening(false)
    recognition.onerror = ({ error }) => {
      if (error === 'not-allowed') onProblem('Allow the microphone in your browser to speak to Genie.')
      else if (error !== 'no-speech' && error !== 'aborted') onProblem('Voice did not work this time. You can type instead.')
    }
    current.current = recognition
    recognition.start()
    setListening(true)
  }

  function speak(text: string) {
    const words = new SpeechSynthesisUtterance(text.replace(/\*\*|^[-•*] /gm, '').replace(/₹\s?/g, 'rupees '))
    words.lang = /[\u0900-\u097F]/.test(text) ? 'hi-IN' : 'en-IN'
    speechSynthesis.speak(words)
  }

  return { supported: !!Recognizer, listening, listen, stop: () => current.current?.stop(), speak }
}
