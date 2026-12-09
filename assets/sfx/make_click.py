"""Génère click.wav : déclencheur d'appareil photo synthétique (deux claquements de rideau), libre de droits."""
from pathlib import Path

import numpy as np
import scipy.signal as sg
import soundfile as sf

SR = 48000
rng = np.random.default_rng(7)


def burst(dur: float, decay: float, lo: float, hi: float, gain: float) -> np.ndarray:
    n = int(SR * dur)
    x = rng.standard_normal(n) * np.exp(-np.arange(n) / (SR * decay))
    return gain * sg.sosfilt(sg.butter(4, [lo, hi], "bandpass", fs=SR, output="sos"), x)


out = np.zeros(int(SR * 0.12))
a = burst(0.03, 0.004, 1800, 9000, 1.0)   # ouverture du rideau
b = burst(0.04, 0.006, 1200, 7000, 0.8)   # fermeture
thump = 0.5 * np.sin(2 * np.pi * 140 * np.arange(int(SR * 0.02)) / SR) * np.exp(-np.arange(int(SR * 0.02)) / (SR * 0.004))
out[: len(a)] += a
out[: len(thump)] += thump
k = int(SR * 0.045)
out[k : k + len(b)] += b
out /= np.abs(out).max() / 0.9
sf.write(Path(__file__).with_name("click.wav"), out.astype(np.float32), SR, subtype="PCM_16")
