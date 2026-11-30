const COPY = {
  en: ['Review the transcript', 'The location or some words are uncertain. Edit the text, then confirm.', 'Confirm and send', 'Discard', 'Allow business insights', 'Your stated project preferences can be saved for staff reports. No audio or contact details are saved in client insights. Turn this off to exclude new turns.', 'Client insights', 'Recording stops after 30 seconds. You can stop it sooner.'],
  fr: ['Vérifier la transcription', 'Le lieu ou certains mots sont incertains. Corrigez le texte, puis confirmez.', 'Confirmer et envoyer', 'Annuler', 'Autoriser les statistiques métier', 'Vos préférences déclarées peuvent être enregistrées pour les rapports des agents. Les statistiques clients ne stockent ni audio ni coordonnées. Désactivez pour exclure les nouveaux messages.', 'Analyse des clients', 'Enregistrement limité à 30 secondes. Vous pouvez l’arrêter avant.'],
  ar: ['مراجعة النص الصوتي', 'الموقع أو بعض الكلمات غير مؤكدة. عدّل النص ثم أكّده.', 'تأكيد وإرسال', 'إلغاء', 'السماح بإحصاءات المشروع', 'يمكن حفظ تفضيلات مشروعك المصرّح بها لتقارير الموظفين، دون تسجيل صوتي أو بيانات اتصال في إحصاءات العملاء. عطّل الخيار لاستبعاد الرسائل الجديدة.', 'تحليل العملاء', 'يتوقف التسجيل بعد 30 ثانية ويمكنك إيقافه قبل ذلك.'],
  de: ['Transkript prüfen', 'Der Ort oder einige Wörter sind unsicher. Bearbeiten und bestätigen Sie den Text.', 'Bestätigen und senden', 'Verwerfen', 'Geschäftsstatistik erlauben', 'Ihre angegebenen Projektwünsche können für interne Berichte gespeichert werden. Keine Audiodaten oder Kontaktdaten in der Kundenanalyse. Deaktivieren, um neue Nachrichten auszuschließen.', 'Kundenanalyse', 'Aufnahmen sind auf 30 Sekunden begrenzt. Sie können früher stoppen.'],
  tr: ['Dökümü kontrol edin', 'Yer veya bazı kelimeler belirsiz. Metni düzenleyip onaylayın.', 'Onayla ve gönder', 'Vazgeç', 'İş istatistiklerine izin ver', 'Belirttiğiniz proje tercihleri personel raporları için kaydedilebilir. Müşteri analizinde ses veya iletişim bilgileri saklanmaz. Yeni mesajları hariç tutmak için kapatın.', 'Müşteri analizi', 'Kayıt 30 saniye ile sınırlıdır. Daha erken durdurabilirsiniz.'],
  es: ['Revisar transcripción', 'El lugar o algunas palabras son inciertos. Edite y confirme el texto.', 'Confirmar y enviar', 'Descartar', 'Permitir estadísticas comerciales', 'Las preferencias declaradas pueden guardarse para informes internos, sin audio ni datos de contacto en el análisis de clientes. Desactive para excluir mensajes nuevos.', 'Análisis de clientes', 'La grabación se limita a 30 segundos. Puede detenerla antes.'],
  it: ['Controllare la trascrizione', 'Il luogo o alcune parole sono incerti. Modifichi e confermi il testo.', 'Conferma e invia', 'Annulla', 'Consenti statistiche commerciali', 'Le preferenze dichiarate possono essere salvate per rapporti interni, senza audio o contatti nell’analisi clienti. Disattivi per escludere i nuovi messaggi.', 'Analisi clienti', 'La registrazione è limitata a 30 secondi. Può interromperla prima.'],
};
const KEYS = ['review', 'reviewHint', 'confirm', 'discard', 'insights', 'insightsHint', 'clients', 'recordingHint'];
export function conversationCopy(lang, key) {
  const locale = ['tn', 'dz', 'ly'].includes(lang) ? 'ar' : lang;
  if (key === 'interrupted') return { fr:'La réponse a été interrompue. Vous pouvez réessayer.', ar:'توقّف الرد قبل اكتماله. يمكنك إعادة المحاولة.', de:'Die Antwort wurde unterbrochen. Sie können es erneut versuchen.', tr:'Yanıt kesildi. Yeniden deneyebilirsiniz.', es:'La respuesta se interrumpió. Puede intentarlo de nuevo.', it:'La risposta è stata interrotta. Può riprovare.' }[locale] || 'The reply was interrupted. You can retry.';
  if (key === 'busy') return { fr:'La reconnaissance vocale traite déjà un enregistrement. Réessayez dans un instant ou écrivez votre question.', ar:'التعرف الصوتي يعالج تسجيلاً آخر. أعد المحاولة بعد لحظات أو اكتب سؤالك.', de:'Die Spracherkennung verarbeitet gerade eine andere Aufnahme. Versuchen Sie es gleich erneut oder schreiben Sie Ihre Frage.', tr:'Ses tanıma şu anda başka bir kaydı işliyor. Biraz sonra tekrar deneyin veya sorunuzu yazın.', es:'El reconocimiento de voz está procesando otra grabación. Reinténtelo en un momento o escriba su pregunta.', it:'Il riconoscimento vocale sta elaborando un’altra registrazione. Riprovi tra poco o scriva la domanda.' }[locale] || 'Speech recognition is processing another recording. Try again shortly or type your question.';
  return (COPY[locale] || COPY.en)[KEYS.indexOf(key)] || key;
}

export function openingMessage(lang) {
  return {
    fr: 'Bonjour, je suis Dalila, la conseillère IA de l’AFI. Je peux vous aider à comparer les terrains industriels, les coûts et les démarches. Quel projet envisagez-vous ?',
    en: 'Hello, I’m Dalila, AFI’s AI advisor. I can help compare industrial plots, costs and acquisition steps. What project do you have in mind?',
    ar: 'مرحباً، أنا دليلة، المستشارة الذكية للوكالة العقارية الصناعية. أساعدك على مقارنة المقاسم والتكاليف ومراحل الاقتناء. ما المشروع الذي تفكر فيه؟',
    tn: 'عسلامة! أنا دليلة، المستشارة الذكية متاع الوكالة العقارية الصناعية. نعاونك تلقى أرض صناعية وتفهم السوم والإجراءات. شنوة مشروعك؟',
    dz: 'أهلاً بيك، أنا دليلة، مستشارة الوكالة العقارية الصناعية في تونس. نعاونك تقارن الأراضي الصناعية والتكاليف والإجراءات. واش هو مشروعك؟',
    ly: 'أهلاً بيك، أنا دليلة، مستشارة الوكالة العقارية الصناعية في تونس. نقدر نعاونك تقارن الأراضي الصناعية والتكاليف والإجراءات. شن مشروعك؟',
    de: 'Guten Tag, ich bin Dalila, die KI-Beraterin der AFI. Ich helfe Ihnen, Industriegrundstücke, Kosten und Erwerbsschritte zu vergleichen. Welches Projekt planen Sie?',
    tr: 'Merhaba, ben AFI’nin yapay zekâ danışmanı Dalila. Sanayi arsalarını, maliyetleri ve satın alma adımlarını karşılaştırmanıza yardımcı olurum. Nasıl bir proje planlıyorsunuz?',
    es: 'Hola, soy Dalila, la asesora de IA de AFI. Puedo ayudarle a comparar terrenos industriales, costes y trámites de adquisición. ¿Qué proyecto tiene en mente?',
    it: 'Buongiorno, sono Dalila, la consulente IA di AFI. Posso aiutarla a confrontare terreni industriali, costi e procedure di acquisto. Quale progetto ha in mente?',
  }[lang] || openingMessage('en');
}
