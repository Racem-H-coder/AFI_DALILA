import React from 'react';

export default function App() {
  return (
    <div className="min-h-screen flex flex-col items-center justify-center bg-afi-ice p-6">
      <div className="max-w-xl w-full bg-white rounded-2xl shadow-lg p-8 text-center border-t-4 border-afi-blue">
        <img
          src="/assets/logo-afi.png"
          alt="AFI Tunisie"
          className="h-16 mx-auto mb-4 object-contain"
        />
        <img
          src="/assets/dalila-mascot.png"
          alt="Dalila — Mascotte AFI"
          className="w-28 h-28 mx-auto mb-4 rounded-full object-cover border-4 border-afi-cyan shadow"
        />
        <h1 className="text-2xl font-bold text-afi-deep mb-2">
          Dalila — Conseillère IA Investisseurs
        </h1>
        <p className="text-slate-600 text-sm">
          Agence Foncière Industrielle (AFI) — Tunisie. Socle prêt pour l&apos;interface multilingue &amp; vocale.
        </p>
      </div>
    </div>
  );
}
