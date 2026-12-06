# Application icons

An AXF manifest can use an ordinary PNG instead of manually encoding monochrome
pixels. Put the image beside the manifest and name it relative to that manifest:

```json
{
  "icon": "icon.png"
}
```

For explicit conversion settings:

```json
{
  "icon": {
    "file": "art/icon.png",
    "width": 16,
    "height": 16,
    "threshold": 128,
    "invert": false
  }
}
```

The packer applies EXIF orientation, fits the image inside the requested size
without stretching, composites transparency over white, and converts to the
existing LCD monochrome icon format. The default is 16 × 16. A pixel darker
than the threshold becomes an ink pixel; `invert` reverses the result. Animated
images and malformed or conflicting settings are rejected. Keep shapes simple
and check the actual 16 × 16 result on the original Apps Catalog.

The existing `{ "width": 16, "height": 16, "format": 1, "data_hex": "..." }`
form remains valid and produces the same metadata representation. PNG support
does not define a second on-device icon format. Image paths are resolved relative
to the manifest, independent of the build command's working directory. Build
receipts record the source image checksum so the conversion can be reproduced.

See [Hello World](hello-world.md) for the complete independent build and package
workflow, and [native App distribution](native-app-distribution.md) for transport
containers and their verified interoperability scope.
