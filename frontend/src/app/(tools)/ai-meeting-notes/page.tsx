'use client';

import React from 'react';
import SynthesisWorkbench, {
  SynthesisWorkbenchConfig,
} from '@/components/ai/SynthesisWorkbench';

const MEETINGS_CONFIG: SynthesisWorkbenchConfig = {
  specialist: 'meetings',
  titleEs: 'Sintetizador de Reuniones y Transcripciones',
  titleEn: 'Meeting & Transcript Synthesizer',
  subtitleEs:
    'Convierte subtítulos (SRT/VTT), minutas, notas o grabaciones de audio/video (vía Whisper local) en actas claras, tablas de tareas con responsables y apuntes por marcas de tiempo.',
  subtitleEn:
    'Turn captions (SRT/VTT), transcripts, notes, or direct audio/video recordings (via local Whisper) into clear minutes, owner task tables, and timestamped lecture notes.',
  accepts: ['.srt', '.vtt', '.txt', '.md', '.docx', '.mp3', '.wav', '.m4a', '.mp4', '.ogg', '.mkv'],
  acceptsHint: 'SRT · VTT · TXT · MD · DOCX · MP3/WAV/M4A/MP4 (Whisper)',
  pastePlaceholderEs: 'Pega aquí la transcripción, subtítulos o apuntes crudos de la reunión...',
  pastePlaceholderEn: 'Paste meeting notes, raw transcript, or interview log here...',
  focusPlaceholderEs: 'Ej. Lista solo los compromisos del equipo de producto para esta semana',
  focusPlaceholderEn: 'E.g. List only product team action items due this week',
  defaultMode: 'minutes',
  modes: [
    {
      id: 'minutes',
      labelEs: 'Acta de Reunión',
      labelEn: 'Meeting Minutes',
      descEs: 'Participantes, temas tratados, decisiones y acuerdos.',
      descEn: 'Participants, agenda topics, decisions, and agreements.',
    },
    {
      id: 'action_items',
      labelEs: 'Tareas y Responsables',
      labelEn: 'Action Items & Owners',
      descEs: 'Tabla estructurada de entregables, responsables y plazos.',
      descEn: 'Structured table of deliverables, owners, and due dates.',
    },
    {
      id: 'lecture_podcast',
      labelEs: 'Clase o Podcast',
      labelEn: 'Lecture / Podcast',
      descEs: 'Bloques temáticos con marcas [MM:SS], ideas y referencias.',
      descEn: 'Timestamped thematic notes, core ideas, and references.',
    },
    {
      id: 'interview_client',
      labelEs: 'Entrevista o Cliente',
      labelEn: 'Interview / Client',
      descEs: 'Necesidades, requisitos, objeciones y siguientes pasos.',
      descEn: 'Pain points, requirements, objections, and next steps.',
    },
    {
      id: 'custom',
      labelEs: 'Enfoque Personalizado',
      labelEn: 'Custom Focus',
      descEs: 'Extrae exactamente lo que indiques en la instrucción.',
      descEn: 'Extracts exactly what you specify in your prompt.',
    },
  ],
};

export default function AiMeetingNotesPage() {
  return <SynthesisWorkbench config={MEETINGS_CONFIG} />;
}
