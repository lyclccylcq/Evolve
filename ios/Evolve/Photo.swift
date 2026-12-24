import SwiftUI
#if os(iOS)
import PhotosUI
import AVFoundation
import ImageIO

/// Decode a bounded thumbnail, apply orientation and re-encode without EXIF or location.
enum Photo {
    static func prepare(_ bytes: Data) throws -> Data {
        guard bytes.count <= 50 * 1024 * 1024,
              let source = CGImageSourceCreateWithData(bytes as CFData, nil) else { throw Problem("照片无法读取或超过 50 MB") }
        for side in [1600, 1280, 960, 720] {
            let options: [CFString:Any] = [kCGImageSourceCreateThumbnailFromImageAlways:true,
                                         kCGImageSourceCreateThumbnailWithTransform:true,
                                         kCGImageSourceThumbnailMaxPixelSize:side]
            guard let image = CGImageSourceCreateThumbnailAtIndex(source, 0, options as CFDictionary) else { break }
            for quality: CGFloat in [0.86,0.72,0.55] {
                if let data = UIImage(cgImage: image).jpegData(compressionQuality: quality), data.count <= 640 * 1024 { return data }
            }
        }
        throw Problem("照片无法压缩，请重新拍摄")
    }
}

struct Camera: UIViewControllerRepresentable {
    let result: (Data?) -> Void
    func makeCoordinator() -> Coordinator { Coordinator(result) }
    func makeUIViewController(context: Context) -> UIImagePickerController {
        let view = UIImagePickerController()
        view.sourceType = .camera
        view.delegate = context.coordinator
        return view
    }
    func updateUIViewController(_ view: UIImagePickerController, context: Context) {}
    final class Coordinator: NSObject, UIImagePickerControllerDelegate, UINavigationControllerDelegate {
        let result: (Data?) -> Void
        init(_ result: @escaping (Data?) -> Void) { self.result = result }
        func imagePickerControllerDidCancel(_ picker: UIImagePickerController) { result(nil) }
        func imagePickerController(_ picker: UIImagePickerController, didFinishPickingMediaWithInfo info: [UIImagePickerController.InfoKey: Any]) {
            result((info[.originalImage] as? UIImage)?.jpegData(compressionQuality: 0.95))
        }
    }
}
#endif

struct PhotoInput: View {
    @Binding var data: Data?
    @State private var work = Work()
    #if os(iOS)
    @State private var file: PhotosPickerItem?
    @State private var camera = false
    #endif
    var body: some View {
        #if os(iOS)
        HStack {
            if let data, let image = UIImage(data: data) {
                Image(uiImage: image).resizable().scaledToFill().frame(width: 62,height: 62)
                    .clipShape(RoundedRectangle(cornerRadius: 12))
                Button("移除") { self.data = nil }
            }
            Button {
                work.run {
                    guard UIImagePickerController.isSourceTypeAvailable(.camera),
                          await AVCaptureDevice.requestAccess(for: .video) else { throw Problem("相机不可用，请允许相机权限或从相册选择") }
                    camera = true
                }
            } label: { Label(data == nil ? "拍照" : "重拍", systemImage: "camera") }
            PhotosPicker(selection: $file, matching: .images) { Label("相册", systemImage: "photo") }
        }
        .fullScreenCover(isPresented: $camera) {
            Camera { bytes in
                camera = false
                if let bytes { work.run { try await prepare(bytes) } }
            }.ignoresSafeArea()
        }
        .onChange(of: file) { _, value in
            guard let value else { return }
            work.run {
                defer { file = nil }
                guard let bytes = try await value.loadTransferable(type: Data.self) else { throw Problem("无法载入照片") }
                try await prepare(bytes)
            }
        }.handling(work)
        #else
        EmptyView()
        #endif
    }
    #if os(iOS)
    func prepare(_ bytes: Data) async throws {
        data = try await Task.detached(priority: .userInitiated) { try Photo.prepare(bytes) }.value
    }
    #endif
}
