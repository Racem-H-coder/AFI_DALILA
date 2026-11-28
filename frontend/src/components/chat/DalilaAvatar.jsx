import React from 'react';

// Official Dalila character (public/assets/dalila-mascot.png). The full-body
// image is cropped to the face for avatars — never stretched or redrawn.
export default function DalilaAvatar({ size = 40, ring = true, status }) {
  return (
    <span
      className={`relative inline-block shrink-0 overflow-hidden rounded-full bg-gradient-to-b from-afi-softcyan to-white ${
        ring ? 'ring-2 ring-afi-cyan ring-offset-2 ring-offset-white' : ''
      }`}
      style={{ width: size, height: size }}
    >
      <img
        src="/assets/dalila-mascot.png"
        alt="Dalila"
        className="absolute max-w-none"
        style={{ width: size * 2.6, left: '50%', top: -size * 0.12, transform: 'translateX(-50%)' }}
        draggable={false}
      />
      {status && (
        <span
          className="absolute bottom-0 end-0 h-3 w-3 rounded-full border-2 border-white bg-afi-green"
          aria-hidden
        />
      )}
    </span>
  );
}
