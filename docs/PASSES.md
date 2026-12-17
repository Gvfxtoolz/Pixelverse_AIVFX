# EXR pass reference (measured on `shots/SH010/v001/exr_sample`, Blender 4.5.17 LTS, Cycles)

One multilayer OpenEXR per frame, layer name `ViewLayer`. Original EXRs are never rewritten: `make_guides.py` and `exr_verify.py` only read them,
and `guides.json` records the SHA-256 of every source frame. 70 channels per frame. File size at 960x540, 32-bit, ZIP: **about 98 MB per frame**.

## Colour and units
* Colour passes are **scene-linear Rec.709** (Blender's working space). No view transform is applied in the file.
* Data passes (Depth, Normal, Position, Vector, Cryptomatte, Denoising data) are float32 and are never colour-converted. With `exr_depth = "16"` only the colour passes become half float.
* Units are metres. Axes are Blender's: X right, Y forward, Z up.

## Channels
| Channel (prefix `ViewLayer.`) | Meaning | Space / notes |
|---|---|---|
| `Combined.RGBA` | beauty | scene-linear |
| `Combined_sun`, `_fill`, `_world`, `_sign`, `_interior_glow` `.RGB` | beauty from one light group each; they sum to Combined | `sun`=SUN, `fill`=FILL, `world`=world light, `sign`=Sign_Neon + Billboard_Reflect, `interior_glow`=Interior_Light (checked: median error 1.2e-7) |
| `Depth.Z` | distance along the camera view axis | metres, camera space, background = 1e10 |
| `Normal.XYZ` | surface normal | **world space**, unit length |
| `Position.XYZ` | world position | world space, metres |
| `Vector.XYZW` | motion vectors | screen pixels. XY = previous -> current (stored as -(current - previous)), ZW = current -> next. Checked against camera re-projection to 0.0001 px |
| `DiffDir/DiffInd/DiffCol` | diffuse direct, indirect, colour | `Diffuse = (Dir + Ind) * Col` |
| `GlossDir/GlossInd/GlossCol` | glossy (specular) direct, indirect, colour | |
| `TransDir/TransInd/TransCol` | transmission | glass window |
| `Emit`, `Env` | emission, environment | |
| `BaseColor.RGB` | **base-colour AOV**, injected into every Principled material at render time (not saved into the .blend) | tracks DiffCol on the facade: correlation 1.0000. Materials without a Principled shader (glass, emission, billboard) are listed in `*_exr_render.json` under `skipped_no_principled` |
| `CryptoObject00-02`, `CryptoMaterial00-02`, `CryptoAsset00-02` | Cryptomattes, depth 6 | MurmurHash3_32; the name manifest is in the EXR header (`cryptomatte/<id>/manifest`). Decoded coverage sums to 1 on object pixels; sky carries no ID |
| `Denoising Albedo / Normal / Depth` | denoiser feature passes | |

Volume passes are only written when the scene contains a volume (`volume_passes` in the render manifest; false for this shot).

## What was checked on pixel values (all PASS, frames 1, 2, 24, 25, 48)
Depth.Z equals Position projected on the camera axis (1e-7); Position re-projects onto its own pixel (0.01 px at the 99th percentile);
normals are unit length (median error 2.6e-4) and the pillar normal is radial to 0.7 degrees; Combined equals the sum of its component passes (1.5e-7);
light groups sum to Combined (1.2e-7); decoded Cryptomatte mattes land on the right geometry (pillar matte radius error 0.0002 m);
Vector.XY matches the camera motion (frame 2 and frame 25).

Not covered by the delivered sample: `Vector.ZW` (next-frame vectors) needs the following frame, which the sample did not contain.
It was checked on an earlier 3-frame consecutive test only. Volume passes were not tested because the shot has no volume.

## AI guide videos (`guides_*/guides.json` has every mapping)
* `guide_depth.mp4`: `g = clip((1/z - 1/far) / (1/near - 1/far), 0, 1)`, background 0. **near/far are fixed once for the whole shot** (this shot: 4.96 m / 51.35 m), so the same distance always gets the same grey value.
* `guide_normal.mp4`: camera-space normal, `rgb = n * 0.5 + 0.5`. `guide_mask.mp4`: white = AI may change, black = protected Cryptomatte objects.
* `guide_beauty.mp4`: display-referred beauty (exposure, ACES filmic fit, sRGB). `guides.json` stores the conversion and its numerical inverse.
* All guide videos are lossless RGB H.264 (qp 0). The ComfyUI file-I/O self-test (video in, frames and video out) returned the pixels within 1 of 255; no AI model was involved.
