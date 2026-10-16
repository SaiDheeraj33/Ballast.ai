import { useCallback, useEffect, useRef, useState } from "react";

/**
 * Browser-native voice I/O (Web Speech API): free, no API keys, works in Chrome / Edge / Safari.
 * STT: SpeechRecognition with interim results; TTS: speechSynthesis with a best-effort voice match.
 */

type Recognition = any;

function getRecognitionCtor(): (new () => Recognition) | null {
  const w = window as any;
  return w.SpeechRecognition || w.webkitSpeechRecognition || null;
}

export const speechSupport = {
  stt: typeof window !== "undefined" && !!getRecognitionCtor(),
  tts: typeof window !== "undefined" && "speechSynthesis" in window,
};

function pickVoice(lang: string, hint: string): SpeechSynthesisVoice | null {
  const voices = window.speechSynthesis?.getVoices() ?? [];
  if (!voices.length) return null;
  const base = lang.split("-")[0];
  const exact = voices.filter((v) => v.lang?.toLowerCase() === lang.toLowerCase());
  const sameBase = voices.filter((v) => v.lang?.toLowerCase().startsWith(base));
  const pool = exact.length ? exact : sameBase.length ? sameBase : voices;
  const female = /female|zira|heera|samantha|veena|google uk english female|aria|jenny|neerja/i;
  const male = /male|david|ravi|daniel|guy|prabhat|google uk english male/i;
  const wanted = hint === "female" ? female : hint === "male" ? male : null;
  return (wanted && pool.find((v) => wanted.test(v.name))) || pool.find((v) => /google|natural|neural/i.test(v.name)) || pool[0];
}

export function useSpeech(opts: { lang: string; rate?: number; pitch?: number; voiceHint?: string }) {
  const [listening, setListening] = useState(false);
  const [speaking, setSpeaking] = useState(false);
  const [interim, setInterim] = useState("");
  const [error, setError] = useState<string | null>(null);
  const recRef = useRef<Recognition | null>(null);
  const onFinalRef = useRef<((text: string) => void) | null>(null);

  useEffect(() => {
    // voices load asynchronously in Chrome
    window.speechSynthesis?.getVoices();
    return () => {
      recRef.current?.abort?.();
      window.speechSynthesis?.cancel();
    };
  }, []);

  const speak = useCallback(
    (text: string) =>
      new Promise<void>((resolve) => {
        if (!speechSupport.tts || !text) return resolve();
        window.speechSynthesis.cancel();
        const u = new SpeechSynthesisUtterance(text.replace(/₹/g, "rupees "));
        u.lang = opts.lang;
        u.rate = opts.rate ?? 1;
        u.pitch = opts.pitch ?? 1;
        const v = pickVoice(opts.lang, opts.voiceHint ?? "");
        if (v) u.voice = v;
        u.onstart = () => setSpeaking(true);
        u.onend = () => {
          setSpeaking(false);
          resolve();
        };
        u.onerror = () => {
          setSpeaking(false);
          resolve();
        };
        window.speechSynthesis.speak(u);
      }),
    [opts.lang, opts.rate, opts.pitch, opts.voiceHint],
  );

  const stopSpeaking = useCallback(() => {
    window.speechSynthesis?.cancel();
    setSpeaking(false);
  }, []);

  const listen = useCallback(
    (onFinal: (text: string) => void) => {
      const Ctor = getRecognitionCtor();
      if (!Ctor) {
        setError("Speech recognition is not supported in this browser - use Chrome or Edge, or type instead.");
        return;
      }
      stopSpeaking(); // barge-in: user starts talking, agent stops
      recRef.current?.abort?.();
      const rec = new Ctor();
      rec.lang = opts.lang;
      rec.interimResults = true;
      rec.continuous = false;
      rec.maxAlternatives = 1;
      onFinalRef.current = onFinal;
      let finalText = "";
      rec.onresult = (e: any) => {
        let text = "";
        for (let i = e.resultIndex; i < e.results.length; i++) {
          const r = e.results[i];
          if (r.isFinal) finalText += r[0].transcript;
          else text += r[0].transcript;
        }
        setInterim(finalText + text);
      };
      rec.onerror = (e: any) => {
        if (e.error !== "no-speech" && e.error !== "aborted") setError(`Microphone: ${e.error}`);
      };
      rec.onend = () => {
        setListening(false);
        setInterim("");
        const t = finalText.trim();
        if (t) onFinalRef.current?.(t);
      };
      setError(null);
      setListening(true);
      rec.start();
      recRef.current = rec;
    },
    [opts.lang, stopSpeaking],
  );

  const stopListening = useCallback(() => recRef.current?.stop?.(), []);

  return { listening, speaking, interim, error, speak, stopSpeaking, listen, stopListening, setError };
}
