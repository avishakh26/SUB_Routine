"use client";

import { useEffect, useRef, useState } from "react";

type Recognition = {
  lang: string;
  onresult: (event: { results: SpeechRecognitionResultList }) => void;
  onerror: (event: { error: string }) => void;
  onend: () => void;
  start(): void;
  stop(): void;
  abort(): void;
};
type RecognitionConstructor = new () => Recognition;
type VoiceWindow = Window & {
  SpeechRecognition?: RecognitionConstructor;
  webkitSpeechRecognition?: RecognitionConstructor;
};

const errors: Record<string, string> = {
  "not-allowed": "Allow microphone access in your browser or type your request.",
  "service-not-allowed": "Your browser has disabled speech recognition. You can still type.",
  "audio-capture": "No microphone available. Check your audio input.",
  "no-speech": "No speech detected. Tap the microphone to try again.",
  network: "Speech recognition could not connect. Try again or type your request.",
};

export function useAssistantVoice(draft: string, setDraft: (text: string) => void) {
  const mic = useRef<Recognition | null>(null);
  const speech = useRef<SpeechSynthesisUtterance | null>(null);
  const [listening, setListening] = useState(false);
  const [reading, setReading] = useState<number | null>(null);
  const [notice, setNotice] = useState("");

  useEffect(() => () => {
    const active = mic.current;
    mic.current = null;
    active?.abort();
    if (speech.current) {
      speech.current = null;
      window.speechSynthesis.cancel();
    }
  }, []);

  function silence() {
    if (!speech.current) return;
    speech.current = null;
    window.speechSynthesis.cancel();
    setReading(null);
  }

  function dictate() {
    if (mic.current) {
      mic.current.stop();
      return;
    }
    const browser = window as VoiceWindow;
    const Recognizer = browser.SpeechRecognition ?? browser.webkitSpeechRecognition;
    if (!Recognizer) {
      setNotice("Voice input is unavailable in this browser. Try your keyboard’s dictation button.");
      return;
    }
    silence();
    setNotice("");
    try {
      const active = new Recognizer();
      active.lang = "en-US";
      active.onresult = ({ results }) => {
        if (mic.current !== active) return;
        const words = Array.from(results).filter((r) => r.isFinal).map((r) => r[0].transcript.trim()).join(" ");
        if (!words) return;
        const next = [draft.trimEnd(), words].filter(Boolean).join(" ");
        if (next.length > 2000) {
          setNotice("This would exceed 2,000 characters. Shorten your message and try again.");
          return;
        }
        setDraft(next);
        setNotice("Review the text before sending.");
      };
      active.onerror = ({ error }) => {
        if (mic.current !== active) return;
        mic.current = null;
        setListening(false);
        setNotice(errors[error] ?? "Voice input stopped. Try again or type your request.");
      };
      active.onend = () => {
        if (mic.current !== active) return;
        mic.current = null;
        setListening(false);
      };
      mic.current = active;
      setListening(true);
      active.start();
    } catch {
      mic.current = null;
      setListening(false);
      setNotice("Could not start the microphone. Check your browser permissions.");
    }
  }

  function read(index: number, text: string) {
    silence();
    setNotice("");
    if (reading === index) return;
    if (!window.speechSynthesis || !window.SpeechSynthesisUtterance) {
      setNotice("Spoken replies are unavailable in this browser.");
      return;
    }
    const utterance = new SpeechSynthesisUtterance(text.replaceAll("**", "").replace(/^\s*-\s+/gm, ""));
    utterance.lang = "en-US";
    speech.current = utterance;
    setReading(index);
    utterance.onend = utterance.onerror = (event: SpeechSynthesisEvent) => {
      if (speech.current !== utterance) return;
      speech.current = null;
      setReading(null);
      if (event.type === "error") setNotice("Unable to read this reply aloud. Check your device’s speech settings.");
    };
    window.speechSynthesis.speak(utterance);
  }

  return { listening, reading, notice, dictate, read, clearNotice: () => setNotice("") };
}
