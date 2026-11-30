export function voiceResult(result) {
  return {
    text: String(result?.text || ''),
    metadata: {
      provenance: 'voice',
      detected_lang: result?.detected_lang,
      script: result?.script,
      raw_text: result?.raw_text || '',
      uncertainty: result?.uncertainty || {},
      needs_confirmation: !!result?.uncertainty?.needs_confirmation,
      recognition_id: result?.recognition_id || null,
    },
  };
}
