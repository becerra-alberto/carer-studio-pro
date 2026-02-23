/// Apple Vision OCR CLI — extracts text from an image using VNRecognizeTextRequest.
///
/// Usage:  swift tools/vision_ocr.swift <image_path>
///         .local/bin/vision_ocr <image_path>
///
/// Reads PNG/JPEG/TIFF, outputs recognised text lines to stdout (newline-separated).
/// Exit 0 on success, exit 1 on error (message to stderr).

import AppKit
import Foundation
import Vision

guard CommandLine.arguments.count == 2 else {
    fputs("Usage: vision_ocr <image_path>\n", stderr)
    exit(1)
}

let imagePath = CommandLine.arguments[1]
let url = URL(fileURLWithPath: imagePath)

guard FileManager.default.fileExists(atPath: imagePath) else {
    fputs("Error: file not found: \(imagePath)\n", stderr)
    exit(1)
}

guard let nsImage = NSImage(contentsOf: url),
      let tiffData = nsImage.tiffRepresentation,
      let bitmapRep = NSBitmapImageRep(data: tiffData),
      let cgImage = bitmapRep.cgImage else {
    fputs("Error: could not load image: \(imagePath)\n", stderr)
    exit(1)
}

let semaphore = DispatchSemaphore(value: 0)
var recognisedLines: [String] = []
var ocrError: Error?

let request = VNRecognizeTextRequest { request, error in
    if let error = error {
        ocrError = error
        semaphore.signal()
        return
    }
    guard let observations = request.results as? [VNRecognizedTextObservation] else {
        semaphore.signal()
        return
    }
    for observation in observations {
        if let candidate = observation.topCandidates(1).first {
            recognisedLines.append(candidate.string)
        }
    }
    semaphore.signal()
}

request.recognitionLevel = .accurate
request.usesLanguageCorrection = true

let handler = VNImageRequestHandler(cgImage: cgImage, options: [:])
do {
    try handler.perform([request])
} catch {
    fputs("Error: VNImageRequestHandler failed: \(error.localizedDescription)\n", stderr)
    exit(1)
}

semaphore.wait()

if let error = ocrError {
    fputs("Error: OCR failed: \(error.localizedDescription)\n", stderr)
    exit(1)
}

print(recognisedLines.joined(separator: "\n"))
