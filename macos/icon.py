"""Render the site's vector mark at macOS icon resolutions."""

from pathlib import Path

import Cocoa

folder = Path("build/E-Ton.iconset")
folder.mkdir(exist_ok=True)
logo = Cocoa.NSImage.alloc().initWithContentsOfFile_(
    str(Path("web/public/paper.svg").resolve())
)
for size in (16, 32, 128, 256, 512):
    for scale in (1, 2):
        pixels = size * scale
        canvas = Cocoa.NSBitmapImageRep.alloc().initWithBitmapDataPlanes_pixelsWide_pixelsHigh_bitsPerSample_samplesPerPixel_hasAlpha_isPlanar_colorSpaceName_bytesPerRow_bitsPerPixel_(
            None, pixels, pixels, 8, 4, True, False, Cocoa.NSDeviceRGBColorSpace, 0, 0
        )
        context = Cocoa.NSGraphicsContext.graphicsContextWithBitmapImageRep_(canvas)
        Cocoa.NSGraphicsContext.saveGraphicsState()
        Cocoa.NSGraphicsContext.setCurrentContext_(context)
        logo.drawInRect_(
            ((pixels * 0.09, pixels * 0.09), (pixels * 0.82, pixels * 0.82))
        )
        Cocoa.NSGraphicsContext.restoreGraphicsState()
        suffix = "@2x" if scale == 2 else ""
        file = folder / f"icon_{size}x{size}{suffix}.png"
        file.write_bytes(
            bytes(
                canvas.representationUsingType_properties_(
                    Cocoa.NSBitmapImageFileTypePNG, {}
                )
            )
        )
