// attrapp's camera for an app in a Simulator, which has none (TODO T42). Put into an app with DYLD_INSERT_LIBRARIES,
// it hands AVFoundation a back and a front camera whose pictures come from a host on the Mac (ATTRAPP_CAMERA,
// host:port, 127.0.0.1:5820 unless said; camera-host.swift), over the protocol of docs/knowledge/camera-protocol.md.
//
// The app's own AVCaptureSession, preview layer and outputs stay AVFoundation's. The cameras, their inputs and
// formats, the connections, the codes read and the photos taken are subclasses of AVFoundation's own classes, made
// without its initializers, which would ask for a camera that is not there; the methods of AVFoundation's classes
// that would ask for one are replaced while a session has such a camera in it, and are AVFoundation's otherwise.
// What the library does not do is written down in TODO T42.
//
// Orientation is as on an iPhone held upright. The host sends each picture as it would be seen upright. A video data
// output gets it as the sensor holds it, on its side (a connection's rotation angle 0; 90 gives it upright), and a
// code's bounds and corners are in the sensor's space, as AVFoundation gives them. The preview layer shows it
// upright, mirrored for the front camera. A photo is the latest picture, upright, as JPEG data.
#import <AVFoundation/AVFoundation.h>
#import <CoreMedia/CoreMedia.h>
#import <CoreVideo/CoreVideo.h>
#import <ImageIO/ImageIO.h>
#import <QuartzCore/QuartzCore.h>
#import <UIKit/UIKit.h>
#import <VideoToolbox/VideoToolbox.h>
#import <objc/runtime.h>
#include <netdb.h>
#include <netinet/in.h>
#include <netinet/tcp.h>
#include <sys/socket.h>
#include <unistd.h>

// Apps still use videoOrientation, devicesWithMediaType: and the like, so the library answers them too.
#pragma clang diagnostic ignored "-Wdeprecated-declarations"
#pragma clang diagnostic ignored "-Wdeprecated-implementations"

static void Say(NSString *format, ...) NS_FORMAT_FUNCTION(1, 2);
static void Say(NSString *format, ...) {
    va_list arguments;
    va_start(arguments, format);
    NSString *text = [[NSString alloc] initWithFormat:format arguments:arguments];
    va_end(arguments);
    NSLog(@"attrapp-camera: %@", text);
}

static NSString *Address(void) {
    const char *given = getenv("ATTRAPP_CAMERA");
    return given && *given ? @(given) : @"127.0.0.1:5820";
}

// The answer to the camera question. The library gives it itself, so that no dialog is shown anywhere: a Simulator's
// tccd might hand the question to the Mac.
static AVAuthorizationStatus Access(void) {
    const char *given = getenv("ATTRAPP_CAMERA_ACCESS");
    if (given && !strcmp(given, "denied")) return AVAuthorizationStatusDenied;
    if (given && !strcmp(given, "restricted")) return AVAuthorizationStatusRestricted;
    return AVAuthorizationStatusAuthorized;
}

static NSArray<AVMetadataObjectType> *CodeTypes(void) {
    return @[AVMetadataObjectTypeQRCode, AVMetadataObjectTypeEAN13Code, AVMetadataObjectTypeEAN8Code, AVMetadataObjectTypeUPCECode,
             AVMetadataObjectTypeCode39Code, AVMetadataObjectTypeCode39Mod43Code, AVMetadataObjectTypeCode93Code,
             AVMetadataObjectTypeCode128Code, AVMetadataObjectTypePDF417Code, AVMetadataObjectTypeAztecCode,
             AVMetadataObjectTypeInterleaved2of5Code, AVMetadataObjectTypeITF14Code, AVMetadataObjectTypeDataMatrixCode,
             AVMetadataObjectTypeCodabarCode, AVMetadataObjectTypeGS1DataBarCode, AVMetadataObjectTypeGS1DataBarExpandedCode,
             AVMetadataObjectTypeGS1DataBarLimitedCode, AVMetadataObjectTypeMicroQRCode, AVMetadataObjectTypeMicroPDF417Code];
}

// The sensor's size for a session preset, on its side as a sensor is (width > height).
static CMVideoDimensions SensorSize(NSString *preset) {
    NSDictionary<NSString *, NSArray<NSNumber *> *> *sizes = @{
        AVCaptureSessionPresetPhoto: @[@1440, @1080], AVCaptureSessionPresetHigh: @[@1920, @1080],
        AVCaptureSessionPresetInputPriority: @[@1920, @1080], AVCaptureSessionPreset1920x1080: @[@1920, @1080],
        AVCaptureSessionPreset1280x720: @[@1280, @720], AVCaptureSessionPresetiFrame1280x720: @[@1280, @720],
        AVCaptureSessionPresetiFrame960x540: @[@960, @540], AVCaptureSessionPreset3840x2160: @[@3840, @2160],
        AVCaptureSessionPreset640x480: @[@640, @480], AVCaptureSessionPreset352x288: @[@352, @288],
        AVCaptureSessionPresetMedium: @[@480, @360], AVCaptureSessionPresetLow: @[@192, @144]};
    NSArray<NSNumber *> *size = (preset ? sizes[preset] : nil) ?: @[@1920, @1080];
    return (CMVideoDimensions){size[0].intValue, size[1].intValue};
}

#pragma mark - The cameras and what belongs to them

// AVFoundation's objects keep their state in an object of their own (`_internal`), which its methods that the library
// does not replace read: a missing one crashes them (AVCapturePhotoOutput's init read a format's, camera-run-1), and a
// fresh one of the right class answers them with nothing. Each is handed over with a reference that its owner gives up.
// Not for the codes read, which are made for each picture and need none.
static void GiveInternals(id object) {
    for (Class class = object_getClass(object); class && class != NSObject.class; class = class_getSuperclass(class)) {
        unsigned int count = 0;
        Ivar *ivars = class_copyIvarList(class, &count);
        for (unsigned int index = 0; index < count; index++) {
            const char *type = ivar_getTypeEncoding(ivars[index]);
            size_t length = type ? strlen(type) : 0;
            if (length < 4 || strncmp(type, "@\"", 2) != 0) continue;
            NSString *name = [[NSString alloc] initWithBytes:type + 2 length:length - 3 encoding:NSUTF8StringEncoding];
            Class internal = [name hasSuffix:@"Internal"] ? NSClassFromString(name) : Nil;
            if (internal && !object_getIvar(object, ivars[index])) object_setIvar(object, ivars[index], (__bridge id)CFBridgingRetain([internal new]));
        }
        free(ivars);
    }
}

@interface ATFrameRateRange : AVFrameRateRange
@end

@implementation ATFrameRateRange {
    Float64 _minimum, _maximum;
}

+ (instancetype)from:(Float64)minimum to:(Float64)maximum {
    ATFrameRateRange *range = [self alloc];
    GiveInternals(range);
    range->_minimum = minimum;
    range->_maximum = maximum;
    return range;
}

- (Float64)minFrameRate { return _minimum; }
- (Float64)maxFrameRate { return _maximum; }
- (CMTime)minFrameDuration { return CMTimeMake(1000, (int32_t)(_maximum * 1000)); }
- (CMTime)maxFrameDuration { return CMTimeMake(1000, (int32_t)(_minimum * 1000)); }
@end

@interface ATCameraFormat : AVCaptureDeviceFormat
@end

@implementation ATCameraFormat {
    CMVideoFormatDescriptionRef _description;        // kept for the process's life, as the cameras are
    CMVideoDimensions _photo;
    NSArray<AVFrameRateRange *> *_ranges;
}

+ (instancetype)width:(int32_t)width height:(int32_t)height photoWidth:(int32_t)photoWidth photoHeight:(int32_t)photoHeight {
    ATCameraFormat *format = [self alloc];
    GiveInternals(format);
    CMVideoFormatDescriptionCreate(NULL, kCVPixelFormatType_420YpCbCr8BiPlanarFullRange, width, height, NULL, &format->_description);
    format->_photo = (CMVideoDimensions){photoWidth, photoHeight};
    format->_ranges = @[[ATFrameRateRange from:1 to:60]];
    return format;
}

- (CMVideoDimensions)dimensions { return CMVideoFormatDescriptionGetDimensions(_description); }
- (AVMediaType)mediaType { return AVMediaTypeVideo; }
- (CMFormatDescriptionRef)formatDescription { return _description; }
- (id)figCaptureSourceVideoFormat { return nil; }       // the capture pipeline's own format, which there is none of
- (NSArray<AVFrameRateRange *> *)videoSupportedFrameRateRanges { return _ranges; }
- (float)videoFieldOfView { return 69.4f; }
- (BOOL)isVideoBinned { return NO; }
- (BOOL)isVideoStabilizationModeSupported:(AVCaptureVideoStabilizationMode)mode { return mode == AVCaptureVideoStabilizationModeOff; }
- (CGFloat)videoMaxZoomFactor { return 16; }
- (CGFloat)videoZoomFactorUpscaleThreshold { return 2; }
- (CMTime)minExposureDuration { return CMTimeMake(1, 10000); }
- (CMTime)maxExposureDuration { return CMTimeMake(1, 3); }
- (float)minISO { return 32; }
- (float)maxISO { return 3072; }
- (BOOL)isVideoHDRSupported { return NO; }
- (CMVideoDimensions)highResolutionStillImageDimensions { return _photo; }
- (NSArray<NSValue *> *)supportedMaxPhotoDimensions { return @[[NSValue valueWithBytes:&_photo objCType:@encode(CMVideoDimensions)]]; }
- (AVCaptureAutoFocusSystem)autoFocusSystem { return AVCaptureAutoFocusSystemPhaseDetection; }
- (BOOL)isMultiCamSupported { return NO; }
- (NSArray<NSNumber *> *)supportedColorSpaces { return @[@(AVCaptureColorSpace_sRGB)]; }

- (NSString *)description {
    CMVideoDimensions size = self.dimensions;
    return [NSString stringWithFormat:@"<ATCameraFormat %p: %d x %d, photos %d x %d (attrapp's)>", self, size.width, size.height, _photo.width, _photo.height];
}
@end

@interface ATCameraDevice : AVCaptureDevice
@end

@implementation ATCameraDevice {
    AVCaptureDevicePosition _position;
    NSArray<ATCameraFormat *> *_formats;
    ATCameraFormat *_active;
    CMTime _minimum, _maximum;
    CGFloat _zoom;
    AVCaptureFocusMode _focus;
    AVCaptureExposureMode _exposure;
    AVCaptureWhiteBalanceMode _balance;
    AVCaptureTorchMode _torch;
    AVCaptureFlashMode _flash;
    AVCaptureAutoFocusRangeRestriction _restriction;
    AVCaptureColorSpace _colorSpace;
    CGPoint _focusPoint, _exposurePoint;
    BOOL _subjectArea, _smooth;
    float _bias;
}

+ (instancetype)at:(AVCaptureDevicePosition)position {
    ATCameraDevice *camera = [self alloc];
    GiveInternals(camera);
    camera->_position = position;
    camera->_formats = @[[ATCameraFormat width:640 height:480 photoWidth:640 photoHeight:480],
                         [ATCameraFormat width:1280 height:720 photoWidth:1280 photoHeight:720],
                         [ATCameraFormat width:1920 height:1080 photoWidth:1920 photoHeight:1080],
                         [ATCameraFormat width:1440 height:1080 photoWidth:4032 photoHeight:3024],
                         [ATCameraFormat width:3840 height:2160 photoWidth:3840 photoHeight:2160]];
    camera->_active = camera->_formats[2];
    camera->_minimum = camera->_maximum = CMTimeMake(1, 30);
    camera->_zoom = 1;
    camera->_focus = AVCaptureFocusModeContinuousAutoFocus;
    camera->_exposure = AVCaptureExposureModeContinuousAutoExposure;
    camera->_balance = AVCaptureWhiteBalanceModeContinuousAutoWhiteBalance;
    camera->_focusPoint = camera->_exposurePoint = CGPointMake(0.5, 0.5);
    return camera;
}

- (BOOL)facesUser { return _position == AVCaptureDevicePositionFront; }
- (NSString *)uniqueID { return self.facesUser ? @"com.apple.avfoundation.avcapturedevice.built-in_video:1" : @"com.apple.avfoundation.avcapturedevice.built-in_video:0"; }
- (NSString *)modelID { return @"com.apple.avfoundation.avcapturedevice.built-in_video"; }
- (NSString *)localizedName { return self.facesUser ? @"Front Camera" : @"Back Camera"; }
- (NSString *)manufacturer { return @"Apple Inc."; }
- (AVCaptureDeviceType)deviceType { return AVCaptureDeviceTypeBuiltInWideAngleCamera; }
- (AVCaptureDevicePosition)position { return _position; }
- (BOOL)hasMediaType:(AVMediaType)mediaType { return [mediaType isEqualToString:AVMediaTypeVideo]; }
- (BOOL)supportsAVCaptureSessionPreset:(AVCaptureSessionPreset)preset { return YES; }
- (BOOL)isConnected { return YES; }
- (BOOL)isSuspended { return NO; }
- (BOOL)isVirtualDevice { return NO; }
- (NSArray<AVCaptureDevice *> *)constituentDevices { return @[]; }
- (NSArray<AVCaptureDeviceFormat *> *)formats { return _formats; }
- (AVCaptureDeviceFormat *)activeFormat { return _active; }
- (void)setActiveFormat:(AVCaptureDeviceFormat *)format { if ([format isKindOfClass:ATCameraFormat.class]) _active = (ATCameraFormat *)format; }
- (CMTime)activeVideoMinFrameDuration { return _minimum; }
- (void)setActiveVideoMinFrameDuration:(CMTime)duration { _minimum = CMTIME_IS_VALID(duration) ? duration : CMTimeMake(1, 30); }
- (CMTime)activeVideoMaxFrameDuration { return _maximum; }
- (void)setActiveVideoMaxFrameDuration:(CMTime)duration { _maximum = CMTIME_IS_VALID(duration) ? duration : CMTimeMake(1, 30); }
- (BOOL)lockForConfiguration:(NSError **)error { return YES; }
- (void)unlockForConfiguration {}
- (BOOL)hasTorch { return !self.facesUser; }
- (BOOL)isTorchAvailable { return !self.facesUser; }
- (BOOL)isTorchActive { return _torch == AVCaptureTorchModeOn; }
- (BOOL)isTorchModeSupported:(AVCaptureTorchMode)mode { return !self.facesUser || mode == AVCaptureTorchModeOff; }
- (AVCaptureTorchMode)torchMode { return _torch; }
- (void)setTorchMode:(AVCaptureTorchMode)mode { _torch = mode; }
- (float)torchLevel { return _torch == AVCaptureTorchModeOn ? 1 : 0; }
- (BOOL)setTorchModeOnWithLevel:(float)level error:(NSError **)error { _torch = AVCaptureTorchModeOn; return YES; }
- (BOOL)hasFlash { return !self.facesUser; }
- (BOOL)isFlashAvailable { return !self.facesUser; }
- (BOOL)isFlashModeSupported:(AVCaptureFlashMode)mode { return !self.facesUser || mode == AVCaptureFlashModeOff; }
- (AVCaptureFlashMode)flashMode { return _flash; }
- (void)setFlashMode:(AVCaptureFlashMode)mode { _flash = mode; }
- (BOOL)isFocusModeSupported:(AVCaptureFocusMode)mode { return YES; }
- (AVCaptureFocusMode)focusMode { return _focus; }
- (void)setFocusMode:(AVCaptureFocusMode)mode { _focus = mode; }
- (BOOL)isFocusPointOfInterestSupported { return YES; }
- (CGPoint)focusPointOfInterest { return _focusPoint; }
- (void)setFocusPointOfInterest:(CGPoint)point { _focusPoint = point; }
- (BOOL)isAdjustingFocus { return NO; }
- (BOOL)isAutoFocusRangeRestrictionSupported { return YES; }
- (AVCaptureAutoFocusRangeRestriction)autoFocusRangeRestriction { return _restriction; }
- (void)setAutoFocusRangeRestriction:(AVCaptureAutoFocusRangeRestriction)restriction { _restriction = restriction; }
- (BOOL)isSmoothAutoFocusSupported { return YES; }
- (BOOL)isSmoothAutoFocusEnabled { return _smooth; }
- (void)setSmoothAutoFocusEnabled:(BOOL)enabled { _smooth = enabled; }
- (float)lensPosition { return 0.5f; }
- (BOOL)isExposureModeSupported:(AVCaptureExposureMode)mode { return YES; }
- (AVCaptureExposureMode)exposureMode { return _exposure; }
- (void)setExposureMode:(AVCaptureExposureMode)mode { _exposure = mode; }
- (BOOL)isExposurePointOfInterestSupported { return YES; }
- (CGPoint)exposurePointOfInterest { return _exposurePoint; }
- (void)setExposurePointOfInterest:(CGPoint)point { _exposurePoint = point; }
- (BOOL)isAdjustingExposure { return NO; }
- (CMTime)exposureDuration { return CMTimeMake(1, 60); }
- (float)ISO { return 100; }
- (float)exposureTargetBias { return _bias; }
- (float)minExposureTargetBias { return -8; }
- (float)maxExposureTargetBias { return 8; }

- (void)setExposureTargetBias:(float)bias completionHandler:(void (^)(CMTime))handler {
    _bias = bias;
    if (handler) dispatch_async(dispatch_get_main_queue(), ^{ handler(CMClockGetTime(CMClockGetHostTimeClock())); });
}

- (BOOL)isWhiteBalanceModeSupported:(AVCaptureWhiteBalanceMode)mode { return YES; }
- (AVCaptureWhiteBalanceMode)whiteBalanceMode { return _balance; }
- (void)setWhiteBalanceMode:(AVCaptureWhiteBalanceMode)mode { _balance = mode; }
- (BOOL)isAdjustingWhiteBalance { return NO; }
- (CGFloat)videoZoomFactor { return _zoom; }
- (void)setVideoZoomFactor:(CGFloat)factor { _zoom = MAX(1, MIN(factor, self.maxAvailableVideoZoomFactor)); }
- (void)rampToVideoZoomFactor:(CGFloat)factor withRate:(float)rate { self.videoZoomFactor = factor; }
- (void)cancelVideoZoomRamp {}
- (BOOL)isRampingVideoZoom { return NO; }
- (CGFloat)minAvailableVideoZoomFactor { return 1; }
- (CGFloat)maxAvailableVideoZoomFactor { return self.facesUser ? 4 : 16; }
- (BOOL)isSubjectAreaChangeMonitoringEnabled { return _subjectArea; }
- (void)setSubjectAreaChangeMonitoringEnabled:(BOOL)enabled { _subjectArea = enabled; }
- (BOOL)isLowLightBoostSupported { return NO; }
- (BOOL)isLowLightBoostEnabled { return NO; }
- (AVCaptureColorSpace)activeColorSpace { return _colorSpace; }
- (void)setActiveColorSpace:(AVCaptureColorSpace)space { _colorSpace = space; }
- (BOOL)isGeometricDistortionCorrectionSupported { return NO; }
- (BOOL)isCenterStageActive { return NO; }
- (BOOL)isPortraitEffectActive { return NO; }
- (NSString *)description { return [NSString stringWithFormat:@"<ATCameraDevice %p: %@ (attrapp's)>", self, self.localizedName]; }
@end

static ATCameraDevice *Back, *Front;

@interface ATCameraInput : AVCaptureDeviceInput
@end

@implementation ATCameraInput {
    ATCameraDevice *_camera;
}

+ (instancetype)with:(ATCameraDevice *)camera {
    ATCameraInput *input = [self alloc];
    GiveInternals(input);
    input->_camera = camera;
    return input;
}

- (AVCaptureDevice *)device { return _camera; }
- (NSArray<AVCaptureInputPort *> *)ports { return @[]; }
- (NSArray<AVCaptureInputPort *> *)portsWithMediaType:(AVMediaType)type sourceDeviceType:(AVCaptureDeviceType)deviceType
                                 sourceDevicePosition:(AVCaptureDevicePosition)position { return @[]; }
- (NSString *)description { return [NSString stringWithFormat:@"<ATCameraInput %p: %@ (attrapp's)>", self, _camera.localizedName]; }
@end

@interface ATCameraConnection : AVCaptureConnection
@end

@implementation ATCameraConnection {
    __weak AVCaptureOutput *_output;
    __weak AVCaptureVideoPreviewLayer *_layer;
    CGFloat _angle;
    BOOL _mirrored, _automaticMirroring, _enabled;
    AVCaptureVideoStabilizationMode _stabilization;
}

+ (instancetype)forOutput:(AVCaptureOutput *)output layer:(AVCaptureVideoPreviewLayer *)layer angle:(CGFloat)angle mirrored:(BOOL)mirrored {
    ATCameraConnection *connection = [self alloc];
    GiveInternals(connection);
    connection->_output = output;
    connection->_layer = layer;
    connection->_angle = angle;
    connection->_mirrored = mirrored;
    connection->_automaticMirroring = YES;
    connection->_enabled = YES;
    return connection;
}

- (NSArray<AVCaptureInputPort *> *)inputPorts { return @[]; }
- (AVCaptureOutput *)output { return _output; }
- (AVCaptureVideoPreviewLayer *)videoPreviewLayer { return _layer; }
- (BOOL)isEnabled { return _enabled; }
- (void)setEnabled:(BOOL)enabled { _enabled = enabled; }
- (BOOL)isActive { return YES; }
- (NSArray<AVCaptureAudioChannel *> *)audioChannels { return @[]; }
- (BOOL)isVideoRotationAngleSupported:(CGFloat)angle { return fmod(angle, 90) == 0; }
- (CGFloat)videoRotationAngle { return _angle; }
- (void)setVideoRotationAngle:(CGFloat)angle { _angle = fmod(fmod(angle, 360) + 360, 360); }
- (BOOL)isVideoOrientationSupported { return YES; }

- (AVCaptureVideoOrientation)videoOrientation {
    return _angle == 90 ? AVCaptureVideoOrientationPortrait : _angle == 270 ? AVCaptureVideoOrientationPortraitUpsideDown
         : _angle == 180 ? AVCaptureVideoOrientationLandscapeLeft : AVCaptureVideoOrientationLandscapeRight;
}

- (void)setVideoOrientation:(AVCaptureVideoOrientation)orientation {
    _angle = orientation == AVCaptureVideoOrientationPortrait ? 90 : orientation == AVCaptureVideoOrientationPortraitUpsideDown ? 270
           : orientation == AVCaptureVideoOrientationLandscapeLeft ? 180 : 0;
}

- (BOOL)isVideoMirroringSupported { return YES; }
- (BOOL)isVideoMirrored { return _mirrored; }
- (void)setVideoMirrored:(BOOL)mirrored { _mirrored = mirrored; }
- (BOOL)automaticallyAdjustsVideoMirroring { return _automaticMirroring; }
- (void)setAutomaticallyAdjustsVideoMirroring:(BOOL)automatic { _automaticMirroring = automatic; }
- (BOOL)isVideoStabilizationSupported { return NO; }
- (AVCaptureVideoStabilizationMode)preferredVideoStabilizationMode { return _stabilization; }
- (void)setPreferredVideoStabilizationMode:(AVCaptureVideoStabilizationMode)mode { _stabilization = mode; }
- (AVCaptureVideoStabilizationMode)activeVideoStabilizationMode { return AVCaptureVideoStabilizationModeOff; }
- (BOOL)isCameraIntrinsicMatrixDeliverySupported { return NO; }
- (BOOL)isCameraIntrinsicMatrixDeliveryEnabled { return NO; }
- (CGFloat)videoScaleAndCropFactor { return 1; }
- (CGFloat)videoMaxScaleAndCropFactor { return 1; }
- (NSString *)description { return [NSString stringWithFormat:@"<ATCameraConnection %p: %.0f°%@ (attrapp's)>", self, _angle, _mirrored ? @", mirrored" : @""]; }
@end

@interface ATCodeObject : AVMetadataMachineReadableCodeObject
@end

@implementation ATCodeObject {
    AVMetadataObjectType _kind;
    NSString *_string;
    CGRect _bounds;
    NSArray<NSDictionary *> *_corners;
    CMTime _time, _duration;
}

// A code with its corners in the space they are given in: the sensor's, normalized, or a layer's, in points.
+ (instancetype)code:(AVMetadataObjectType)kind string:(NSString *)string corners:(NSArray<NSValue *> *)points time:(CMTime)time duration:(CMTime)duration {
    ATCodeObject *code = [self alloc];
    code->_kind = kind;
    code->_string = string;
    code->_time = time;
    code->_duration = duration;
    NSMutableArray<NSDictionary *> *corners = [NSMutableArray array];
    CGFloat left = CGFLOAT_MAX, top = CGFLOAT_MAX, right = -CGFLOAT_MAX, bottom = -CGFLOAT_MAX;
    for (NSValue *value in points) {
        CGPoint point = value.CGPointValue;
        [corners addObject:(__bridge_transfer NSDictionary *)CGPointCreateDictionaryRepresentation(point)];
        left = MIN(left, point.x), right = MAX(right, point.x), top = MIN(top, point.y), bottom = MAX(bottom, point.y);
    }
    code->_corners = corners;
    code->_bounds = points.count ? CGRectMake(left, top, right - left, bottom - top) : CGRectZero;
    return code;
}

- (NSArray<NSValue *> *)points {
    NSMutableArray<NSValue *> *points = [NSMutableArray array];
    for (NSDictionary *corner in _corners) {
        CGPoint point = CGPointZero;
        CGPointMakeWithDictionaryRepresentation((__bridge CFDictionaryRef)corner, &point);
        [points addObject:[NSValue valueWithCGPoint:point]];
    }
    return points;
}

- (AVMetadataObjectType)type { return _kind; }
- (NSString *)stringValue { return _string; }
- (CGRect)bounds { return _bounds; }
- (NSArray<NSDictionary *> *)corners { return _corners; }
- (CMTime)time { return _time; }
- (CMTime)duration { return _duration; }
- (CIBarcodeDescriptor *)descriptor { return nil; }

- (NSString *)description {
    return [NSString stringWithFormat:@"<ATCodeObject %p: %@ \"%@\", bounds %@ (attrapp's)>", self, _kind, _string, NSStringFromCGRect(_bounds)];
}
@end

@interface ATResolvedPhotoSettings : AVCaptureResolvedPhotoSettings
@end

@implementation ATResolvedPhotoSettings {
    int64_t _identifier;
    CMVideoDimensions _dimensions;
    BOOL _flash;
}

+ (instancetype)for:(AVCapturePhotoSettings *)settings dimensions:(CMVideoDimensions)dimensions flash:(BOOL)flash {
    ATResolvedPhotoSettings *resolved = [self alloc];
    GiveInternals(resolved);
    resolved->_identifier = settings.uniqueID;
    resolved->_dimensions = dimensions;
    resolved->_flash = flash;
    return resolved;
}

- (int64_t)uniqueID { return _identifier; }
- (CMVideoDimensions)photoDimensions { return _dimensions; }
- (CMVideoDimensions)rawPhotoDimensions { return (CMVideoDimensions){0, 0}; }
- (CMVideoDimensions)previewDimensions { return (CMVideoDimensions){0, 0}; }
- (CMVideoDimensions)embeddedThumbnailDimensions { return (CMVideoDimensions){0, 0}; }
- (CMVideoDimensions)rawEmbeddedThumbnailDimensions { return (CMVideoDimensions){0, 0}; }
- (CMVideoDimensions)portraitEffectsMatteDimensions { return (CMVideoDimensions){0, 0}; }
- (CMVideoDimensions)livePhotoMovieDimensions { return (CMVideoDimensions){0, 0}; }
- (BOOL)isFlashEnabled { return _flash; }
- (BOOL)isRedEyeReductionEnabled { return NO; }
- (BOOL)isStillImageStabilizationEnabled { return NO; }
- (BOOL)isVirtualDeviceFusionEnabled { return NO; }
- (BOOL)isDualCameraFusionEnabled { return NO; }
- (NSUInteger)expectedPhotoCount { return 1; }
- (CMTimeRange)photoProcessingTimeRange { return CMTimeRangeMake(kCMTimeZero, CMTimeMake(50, 1000)); }
- (BOOL)isContentAwareDistortionCorrectionEnabled { return NO; }
- (BOOL)isFastCapturePrioritizationEnabled { return NO; }
@end

@interface ATCapturePhoto : AVCapturePhoto
@end

@implementation ATCapturePhoto {
    id _image;                                       // a CGImage, upright
    NSData *_data;
    ATResolvedPhotoSettings *_settings;
    CMTime _timestamp;
}

+ (instancetype)of:(CGImageRef)image data:(NSData *)data settings:(ATResolvedPhotoSettings *)settings {
    ATCapturePhoto *photo = [self alloc];
    GiveInternals(photo);
    photo->_image = (__bridge id)image;
    photo->_data = data;
    photo->_settings = settings;
    photo->_timestamp = CMClockGetTime(CMClockGetHostTimeClock());
    return photo;
}

- (CMTime)timestamp { return _timestamp; }
- (BOOL)isRawPhoto { return NO; }
- (CVPixelBufferRef)pixelBuffer { return NULL; }
- (CVPixelBufferRef)previewPixelBuffer { return NULL; }
- (NSDictionary *)embeddedThumbnailPhotoFormat { return nil; }
- (AVDepthData *)depthData { return nil; }
- (AVPortraitEffectsMatte *)portraitEffectsMatte { return nil; }
- (AVSemanticSegmentationMatte *)semanticSegmentationMatteForType:(AVSemanticSegmentationMatteType)type { return nil; }
- (AVCameraCalibrationData *)cameraCalibrationData { return nil; }
- (AVCaptureResolvedPhotoSettings *)resolvedSettings { return _settings; }
- (NSInteger)photoCount { return 1; }
- (AVCaptureDeviceType)sourceDeviceType { return AVCaptureDeviceTypeBuiltInWideAngleCamera; }
- (AVCaptureBracketedStillImageSettings *)bracketSettings { return nil; }
- (NSInteger)sequenceCount { return 1; }
- (AVCaptureLensStabilizationStatus)lensStabilizationStatus { return AVCaptureLensStabilizationStatusUnsupported; }
- (NSData *)fileDataRepresentation { return _data; }
- (NSData *)fileDataRepresentationWithCustomizer:(id<AVCapturePhotoFileDataRepresentationCustomizer>)customizer { return _data; }
- (CGImageRef)CGImageRepresentation { return (__bridge CGImageRef)_image; }
- (CGImageRef)previewCGImageRepresentation { return (__bridge CGImageRef)_image; }
- (BOOL)isConstantColorFallbackPhoto { return NO; }

- (NSDictionary<NSString *, id> *)metadata {
    CGImageRef image = (__bridge CGImageRef)_image;
    return @{(NSString *)kCGImagePropertyOrientation: @1, (NSString *)kCGImagePropertyPixelWidth: @(CGImageGetWidth(image)),
             (NSString *)kCGImagePropertyPixelHeight: @(CGImageGetHeight(image))};
}
@end

#pragma mark - A session with a camera in it

@interface ATWeak : NSObject
@property (nonatomic, weak) id object;
@end

@implementation ATWeak
@end

// What the library keeps for each AVCaptureSession it has seen.
@interface ATSession : NSObject
@property (nonatomic, weak) AVCaptureSession *session;
@property (nonatomic, strong) ATCameraInput *input;                    // the camera in it, if any
@property (nonatomic, copy) NSString *preset;
@property (atomic) BOOL running, warned;
@property (atomic) int link;                                           // the host's socket while there is one, else -1
@property (atomic) NSUInteger frames;
@property (atomic, strong) id latest;                                  // the latest picture, a CGImage, upright
@property (nonatomic, strong) NSHashTable<AVCaptureVideoPreviewLayer *> *layers;
@property (nonatomic, strong) NSMutableArray<AVCaptureOutput *> *outputs;   // those AVFoundation's session would not take
@property (nonatomic, strong) NSMutableSet<NSValue *> *busy;          // outputs whose delegate has a frame still
@property (nonatomic, strong) dispatch_queue_t queue;
@end

@implementation ATSession
@end

static char StateKey, OutputKey, LayerKey, ConnectionKey, PictureKey, TypesKey, SettingsKey, TransferKey, DiscoveryKey;

static ATSession *StateOf(AVCaptureSession *session) {
    if (!session) return nil;
    @synchronized (session) {
        ATSession *state = objc_getAssociatedObject(session, &StateKey);
        if (!state) {
            state = [ATSession new];
            state.session = session;
            state.link = -1;
            state.layers = [NSHashTable weakObjectsHashTable];
            state.outputs = [NSMutableArray array];
            state.busy = [NSMutableSet set];
            state.queue = dispatch_queue_create("attrapp-camera.session", DISPATCH_QUEUE_SERIAL);
            objc_setAssociatedObject(session, &StateKey, state, OBJC_ASSOCIATION_RETAIN);
        }
        return state;
    }
}

static void Remember(id object, const void *key, id state) {
    ATWeak *weak = [ATWeak new];
    weak.object = state;
    objc_setAssociatedObject(object, key, weak, OBJC_ASSOCIATION_RETAIN);
}

static id Recall(id object, const void *key) {
    return ((ATWeak *)objc_getAssociatedObject(object, key)).object;
}

// The state of the session an output or a layer is in, when that session has one of the library's cameras.
static ATSession *CameraSessionOfOutput(AVCaptureOutput *output) {
    ATSession *state = Recall(output, &OutputKey);
    return state.input ? state : nil;
}

static ATSession *CameraSessionOfLayer(AVCaptureVideoPreviewLayer *layer) {
    ATSession *state = Recall(layer, &LayerKey);
    return state.input ? state : nil;
}

static ATCameraDevice *CameraOf(ATSession *state) {
    return (ATCameraDevice *)state.input.device;
}

static CMVideoDimensions SensorSizeOf(ATSession *state) {
    return SensorSize(state.preset ?: AVCaptureSessionPresetHigh);
}

static ATCameraConnection *ConnectionOfOutput(AVCaptureOutput *output, ATSession *state) {
    ATCameraConnection *connection = objc_getAssociatedObject(output, &ConnectionKey);
    if (!connection) {
        connection = [ATCameraConnection forOutput:output layer:nil angle:0 mirrored:NO];
        objc_setAssociatedObject(output, &ConnectionKey, connection, OBJC_ASSOCIATION_RETAIN);
    }
    return connection;
}

static ATCameraConnection *ConnectionOfLayer(AVCaptureVideoPreviewLayer *layer, ATSession *state) {
    ATCameraConnection *connection = objc_getAssociatedObject(layer, &ConnectionKey);
    if (!connection) {
        connection = [ATCameraConnection forOutput:nil layer:layer angle:90 mirrored:CameraOf(state).position == AVCaptureDevicePositionFront];
        objc_setAssociatedObject(layer, &ConnectionKey, connection, OBJC_ASSOCIATION_RETAIN);
    }
    return connection;
}

#pragma mark - Geometry

// A point of the upright picture, normalized with the origin top left, in the sensor's space: the back camera's
// sensor lies as the picture turned a quarter to the left (an orientation of `.right` reads it), the front camera's
// as the picture turned and mirrored (`.leftMirrored`).
static CGPoint SensorPointOf(CGPoint upright, BOOL front) {
    return front ? CGPointMake(upright.y, upright.x) : CGPointMake(upright.y, 1 - upright.x);
}

static CGPoint UprightPointOf(CGPoint sensor, BOOL front) {
    return front ? CGPointMake(sensor.y, sensor.x) : CGPointMake(1 - sensor.y, sensor.x);
}

// Where the upright picture is drawn in a preview layer, as its video gravity says.
static CGRect PictureRectIn(AVCaptureVideoPreviewLayer *layer, ATSession *state) {
    CGImageRef latest = (__bridge CGImageRef)state.latest;
    CMVideoDimensions sensor = SensorSizeOf(state);
    CGSize picture = latest ? CGSizeMake(CGImageGetWidth(latest), CGImageGetHeight(latest)) : CGSizeMake(sensor.height, sensor.width);
    CGRect bounds = layer.bounds;
    if ([layer.videoGravity isEqualToString:AVLayerVideoGravityResize] || picture.width <= 0 || picture.height <= 0) return bounds;
    CGFloat across = bounds.size.width / picture.width, down = bounds.size.height / picture.height;
    CGFloat scale = [layer.videoGravity isEqualToString:AVLayerVideoGravityResizeAspectFill] ? MAX(across, down) : MIN(across, down);
    CGSize shown = CGSizeMake(picture.width * scale, picture.height * scale);
    return CGRectMake(CGRectGetMidX(bounds) - shown.width / 2, CGRectGetMidY(bounds) - shown.height / 2, shown.width, shown.height);
}

static BOOL LayerMirrored(AVCaptureVideoPreviewLayer *layer, ATSession *state) {
    return ConnectionOfLayer(layer, state).isVideoMirrored;
}

static CGPoint LayerPointOf(CGPoint sensor, AVCaptureVideoPreviewLayer *layer, ATSession *state) {
    BOOL front = CameraOf(state).position == AVCaptureDevicePositionFront;
    CGPoint upright = UprightPointOf(sensor, front);
    if (LayerMirrored(layer, state)) upright.x = 1 - upright.x;
    CGRect shown = PictureRectIn(layer, state);
    return CGPointMake(shown.origin.x + upright.x * shown.size.width, shown.origin.y + upright.y * shown.size.height);
}

static CGPoint SensorPointOfLayerPoint(CGPoint point, AVCaptureVideoPreviewLayer *layer, ATSession *state) {
    CGRect shown = PictureRectIn(layer, state);
    CGPoint upright = CGPointMake((point.x - shown.origin.x) / shown.size.width, (point.y - shown.origin.y) / shown.size.height);
    if (LayerMirrored(layer, state)) upright.x = 1 - upright.x;
    return SensorPointOf(upright, CameraOf(state).position == AVCaptureDevicePositionFront);
}

static CGRect RectAround(CGPoint a, CGPoint b) {
    return CGRectMake(MIN(a.x, b.x), MIN(a.y, b.y), fabs(a.x - b.x), fabs(a.y - b.y));
}

// The transform from the upright picture's pixels to a buffer's, both with the origin top left: the sensor's way of
// lying, then the connection's rotation clockwise, then its mirroring.
static CGAffineTransform BufferTransform(size_t width, size_t height, BOOL front, CGFloat angle, BOOL mirrored, size_t *bufferWidth, size_t *bufferHeight) {
    // Upright (a, b) to the sensor's buffer (x, y), whose width is the picture's height.
    CGAffineTransform transform = front ? CGAffineTransformMake(0, 1, 1, 0, 0, 0) : CGAffineTransformMake(0, -1, 1, 0, 0, width);
    size_t across = height, down = width;
    int quarters = ((int)lround(angle / 90) % 4 + 4) % 4;
    for (int turn = 0; turn < quarters; turn++) {
        transform = CGAffineTransformConcat(transform, CGAffineTransformMake(0, 1, -1, 0, down, 0));   // (x, y) to (down - y, x)
        size_t swap = across;
        across = down;
        down = swap;
    }
    if (mirrored) transform = CGAffineTransformConcat(transform, CGAffineTransformMake(-1, 0, 0, 1, across, 0));
    *bufferWidth = across;
    *bufferHeight = down;
    return transform;
}

#pragma mark - Pictures from the host

static BOOL ReadAll(int link, void *into, size_t length) {
    uint8_t *at = into;
    while (length) {
        ssize_t got = read(link, at, length);
        if (got <= 0) return NO;
        at += got, length -= (size_t)got;
    }
    return YES;
}

static BOOL WriteAll(int link, const void *from, size_t length) {
    const uint8_t *at = from;
    while (length) {
        ssize_t sent = write(link, at, length);
        if (sent <= 0) return NO;
        at += sent, length -= (size_t)sent;
    }
    return YES;
}

// A message of the protocol: its length after these four bytes, big-endian, then its kind ('J', JSON) and its body.
static void Send(ATSession *state, NSDictionary *message) {
    NSData *body = [NSJSONSerialization dataWithJSONObject:message options:0 error:nil];
    @synchronized (state) {
        int link = state.link;
        if (link < 0 || !body) return;
        uint32_t length = htonl((uint32_t)body.length + 1);
        uint8_t kind = 'J';
        WriteAll(link, &length, 4) && WriteAll(link, &kind, 1) && WriteAll(link, body.bytes, body.length);
    }
}

static int Dial(NSString *address) {
    NSRange colon = [address rangeOfString:@":" options:NSBackwardsSearch];
    NSString *host = colon.location == NSNotFound ? @"127.0.0.1" : [address substringToIndex:colon.location];
    NSString *port = colon.location == NSNotFound ? address : [address substringFromIndex:colon.location + 1];
    struct addrinfo hints = {0}, *found = NULL;
    hints.ai_family = AF_UNSPEC;
    hints.ai_socktype = SOCK_STREAM;
    if (getaddrinfo(host.UTF8String, port.UTF8String, &hints, &found) != 0) return -1;
    int link = -1;
    for (struct addrinfo *each = found; each && link < 0; each = each->ai_next) {
        link = socket(each->ai_family, each->ai_socktype, each->ai_protocol);
        if (link >= 0 && connect(link, each->ai_addr, each->ai_addrlen) != 0) {
            close(link);
            link = -1;
        }
    }
    freeaddrinfo(found);
    if (link >= 0) {
        int one = 1;
        setsockopt(link, IPPROTO_TCP, TCP_NODELAY, &one, sizeof one);
        setsockopt(link, SOL_SOCKET, SO_NOSIGPIPE, &one, sizeof one);
    }
    return link;
}

static NSArray<AVCaptureOutput *> *OutputsOf(ATSession *state) {
    NSMutableArray<AVCaptureOutput *> *outputs = [NSMutableArray array];
    AVCaptureSession *session = state.session;
    if (session) [outputs addObjectsFromArray:session.outputs];      // the replaced getter: AVFoundation's and the library's
    return outputs;
}

static NSArray<AVMetadataObjectType> *TypesOf(AVCaptureMetadataOutput *output) {
    return objc_getAssociatedObject(output, &TypesKey);
}

// The kinds of code that the session's metadata outputs ask for, which the host looks for in its pictures.
static NSArray<NSString *> *CodesWanted(ATSession *state) {
    NSMutableOrderedSet<NSString *> *wanted = [NSMutableOrderedSet orderedSet];
    for (AVCaptureOutput *output in OutputsOf(state))
        if ([output isKindOfClass:AVCaptureMetadataOutput.class]) [wanted addObjectsFromArray:TypesOf((AVCaptureMetadataOutput *)output) ?: @[]];
    return wanted.array;
}

static NSDictionary *StartOf(ATSession *state) {
    CMVideoDimensions sensor = SensorSizeOf(state);
    ATCameraDevice *camera = CameraOf(state);
    CMTime frame = camera.activeVideoMinFrameDuration;
    double fps = CMTIME_IS_VALID(frame) && frame.value > 0 ? (double)frame.timescale / frame.value : 30;
    return @{@"width": @(sensor.height), @"height": @(sensor.width), @"fps": @(fps),
             @"position": camera.position == AVCaptureDevicePositionFront ? @"front" : @"back", @"codes": CodesWanted(state)};
}

static CALayer *PictureLayerOf(AVCaptureVideoPreviewLayer *layer) {
    CALayer *picture = objc_getAssociatedObject(layer, &PictureKey);
    if (!picture) {
        picture = [CALayer layer];
        picture.name = @"attrapp-camera";
        picture.masksToBounds = YES;
        [layer insertSublayer:picture atIndex:0];
        objc_setAssociatedObject(layer, &PictureKey, picture, OBJC_ASSOCIATION_RETAIN);
    }
    return picture;
}

static void Show(ATSession *state, id image) {
    dispatch_async(dispatch_get_main_queue(), ^{
        for (AVCaptureVideoPreviewLayer *layer in state.layers.allObjects) {
            CALayer *picture = PictureLayerOf(layer);
            NSString *gravity = layer.videoGravity;
            [CATransaction begin];
            [CATransaction setDisableActions:YES];
            picture.bounds = CGRectMake(0, 0, layer.bounds.size.width, layer.bounds.size.height);
            picture.position = CGPointMake(CGRectGetMidX(layer.bounds), CGRectGetMidY(layer.bounds));
            picture.contentsGravity = [gravity isEqualToString:AVLayerVideoGravityResizeAspectFill] ? kCAGravityResizeAspectFill
                                    : [gravity isEqualToString:AVLayerVideoGravityResize] ? kCAGravityResize : kCAGravityResizeAspect;
            picture.transform = LayerMirrored(layer, state) ? CATransform3DMakeScale(-1, 1, 1) : CATransform3DIdentity;
            picture.contents = image;
            [CATransaction commit];
        }
    });
}

// A pixel buffer of the output's format from the upright picture, turned as its connection says.
static CVPixelBufferRef PixelsFor(CGImageRef upright, AVCaptureVideoDataOutput *output, ATSession *state) {
    ATCameraConnection *connection = ConnectionOfOutput(output, state);
    NSDictionary *settings = output.videoSettings;
    size_t width = 0, height = 0;
    CGAffineTransform transform = BufferTransform(CGImageGetWidth(upright), CGImageGetHeight(upright), CameraOf(state).position == AVCaptureDevicePositionFront,
                                                  connection.videoRotationAngle, connection.isVideoMirrored, &width, &height);
    size_t wantedWidth = [settings[(id)kCVPixelBufferWidthKey] unsignedLongValue], wantedHeight = [settings[(id)kCVPixelBufferHeightKey] unsignedLongValue];
    CGFloat scaleX = 1, scaleY = 1;
    if (wantedWidth && wantedHeight) {
        scaleX = (CGFloat)wantedWidth / width, scaleY = (CGFloat)wantedHeight / height;
        width = wantedWidth, height = wantedHeight;
    }
    NSDictionary *attributes = @{(id)kCVPixelBufferIOSurfacePropertiesKey: @{}, (id)kCVPixelBufferCGBitmapContextCompatibilityKey: @YES};
    CVPixelBufferRef bgra = NULL;
    if (CVPixelBufferCreate(NULL, width, height, kCVPixelFormatType_32BGRA, (__bridge CFDictionaryRef)attributes, &bgra) != kCVReturnSuccess) return NULL;
    CVPixelBufferLockBaseAddress(bgra, 0);
    CGColorSpaceRef space = CGColorSpaceCreateDeviceRGB();
    CGContextRef context = CGBitmapContextCreate(CVPixelBufferGetBaseAddress(bgra), width, height, 8, CVPixelBufferGetBytesPerRow(bgra), space,
                                                 kCGImageAlphaPremultipliedFirst | kCGBitmapByteOrder32Little);
    CGColorSpaceRelease(space);
    if (context) {
        // Quartz has its origin bottom left; the transforms above have theirs top left.
        CGContextTranslateCTM(context, 0, height);
        CGContextScaleCTM(context, scaleX, -scaleY);
        CGContextConcatCTM(context, transform);
        CGContextTranslateCTM(context, 0, CGImageGetHeight(upright));
        CGContextScaleCTM(context, 1, -1);
        CGContextDrawImage(context, CGRectMake(0, 0, CGImageGetWidth(upright), CGImageGetHeight(upright)), upright);
        CGContextRelease(context);
    }
    CVPixelBufferUnlockBaseAddress(bgra, 0);
    OSType wanted = [settings[(id)kCVPixelBufferPixelFormatTypeKey] unsignedIntValue] ?: kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange;
    if (wanted == kCVPixelFormatType_32BGRA) return bgra;
    CVPixelBufferRef converted = NULL;
    VTPixelTransferSessionRef transfer = (__bridge VTPixelTransferSessionRef)objc_getAssociatedObject(output, &TransferKey);
    if (!transfer && VTPixelTransferSessionCreate(NULL, &transfer) == noErr) {
        objc_setAssociatedObject(output, &TransferKey, (__bridge id)transfer, OBJC_ASSOCIATION_RETAIN);
        CFRelease(transfer);
    }
    if (transfer && CVPixelBufferCreate(NULL, width, height, wanted, (__bridge CFDictionaryRef)@{(id)kCVPixelBufferIOSurfacePropertiesKey: @{}}, &converted) == kCVReturnSuccess &&
        VTPixelTransferSessionTransferImage(transfer, bgra, converted) != noErr) {
        CVPixelBufferRelease(converted);
        converted = NULL;
    }
    CVPixelBufferRelease(bgra);
    return converted;
}

static void FeedVideo(ATSession *state, AVCaptureVideoDataOutput *output, CGImageRef upright, CMTime time, CMTime duration) {
    id<AVCaptureVideoDataOutputSampleBufferDelegate> delegate = output.sampleBufferDelegate;
    dispatch_queue_t queue = output.sampleBufferCallbackQueue;
    if (!delegate || !queue || ![delegate respondsToSelector:@selector(captureOutput:didOutputSampleBuffer:fromConnection:)]) return;
    NSValue *key = [NSValue valueWithNonretainedObject:output];
    @synchronized (state.busy) {
        if ([state.busy containsObject:key]) return;                // a late frame is dropped, as alwaysDiscardsLateVideoFrames does
        [state.busy addObject:key];
    }
    CVPixelBufferRef pixels = PixelsFor(upright, output, state);
    CMVideoFormatDescriptionRef format = NULL;
    CMSampleBufferRef sample = NULL;
    if (pixels && CMVideoFormatDescriptionCreateForImageBuffer(NULL, pixels, &format) == noErr) {
        CMSampleTimingInfo timing = {duration, time, kCMTimeInvalid};
        CMSampleBufferCreateReadyWithImageBuffer(NULL, pixels, format, &timing, &sample);
    }
    if (format) CFRelease(format);
    if (pixels) CVPixelBufferRelease(pixels);
    if (!sample) {
        @synchronized (state.busy) { [state.busy removeObject:key]; }
        return;
    }
    ATCameraConnection *connection = ConnectionOfOutput(output, state);
    dispatch_async(queue, ^{
        [delegate captureOutput:output didOutputSampleBuffer:sample fromConnection:connection];
        CFRelease(sample);
        @synchronized (state.busy) { [state.busy removeObject:key]; }
    });
}

static void FeedCodes(ATSession *state, AVCaptureMetadataOutput *output, NSArray<NSDictionary *> *codes, CMTime time, CMTime duration) {
    id<AVCaptureMetadataOutputObjectsDelegate> delegate = output.metadataObjectsDelegate;
    dispatch_queue_t queue = output.metadataObjectsCallbackQueue;
    NSArray<AVMetadataObjectType> *types = TypesOf(output);
    if (!delegate || !queue || !types.count || ![delegate respondsToSelector:@selector(captureOutput:didOutputMetadataObjects:fromConnection:)]) return;
    BOOL front = CameraOf(state).position == AVCaptureDevicePositionFront;
    CGRect interest = output.rectOfInterest;
    NSMutableArray<AVMetadataObject *> *objects = [NSMutableArray array];
    for (NSDictionary *code in codes) {
        if (![types containsObject:code[@"type"]] || ![code[@"string"] isKindOfClass:NSString.class]) continue;
        NSMutableArray<NSValue *> *corners = [NSMutableArray array];
        for (NSArray<NSNumber *> *corner in code[@"corners"])
            if (corner.count == 2) [corners addObject:[NSValue valueWithCGPoint:SensorPointOf(CGPointMake(corner[0].doubleValue, corner[1].doubleValue), front)]];
        ATCodeObject *object = [ATCodeObject code:code[@"type"] string:code[@"string"] corners:corners time:time duration:duration];
        if (CGRectIsEmpty(interest) || CGRectIntersectsRect(object.bounds, interest)) [objects addObject:object];
    }
    if (!objects.count) return;
    ATCameraConnection *connection = ConnectionOfOutput(output, state);
    dispatch_async(queue, ^{ [delegate captureOutput:output didOutputMetadataObjects:objects fromConnection:connection]; });
}

static CGImageRef Decode(NSData *jpeg) {
    CGImageSourceRef source = CGImageSourceCreateWithData((__bridge CFDataRef)jpeg, NULL);
    if (!source) return NULL;
    CGImageRef image = CGImageSourceCreateImageAtIndex(source, 0, (__bridge CFDictionaryRef)@{(id)kCGImageSourceShouldCacheImmediately: @YES});
    CFRelease(source);
    return image;
}

// What the camera's zoom shows: the middle of the picture, as much smaller as the factor.
static CGImageRef Zoomed(CGImageRef image, CGFloat zoom) {
    if (zoom <= 1.01) return CGImageRetain(image);
    CGFloat width = CGImageGetWidth(image), height = CGImageGetHeight(image);
    CGRect middle = CGRectIntegral(CGRectMake((width - width / zoom) / 2, (height - height / zoom) / 2, width / zoom, height / zoom));
    return CGImageCreateWithImageInRect(image, middle) ?: CGImageRetain(image);
}

static void Picture(ATSession *state, NSDictionary *header, NSData *jpeg) {
    CGImageRef decoded = Decode(jpeg);
    if (!decoded) return;
    CGImageRef image = Zoomed(decoded, CameraOf(state).videoZoomFactor);
    CGImageRelease(decoded);
    id picture = (__bridge_transfer id)image;
    state.latest = picture;
    state.frames += 1;
    if (state.frames == 1) Say(@"first picture, %zu x %zu, from the host", CGImageGetWidth(image), CGImageGetHeight(image));
    Show(state, picture);
    CMTime time = CMClockGetTime(CMClockGetHostTimeClock());
    CMTime duration = CameraOf(state).activeVideoMinFrameDuration;
    NSArray<NSDictionary *> *codes = [header[@"codes"] isKindOfClass:NSArray.class] ? header[@"codes"] : @[];
    for (AVCaptureOutput *output in OutputsOf(state)) {
        if ([output isKindOfClass:AVCaptureVideoDataOutput.class]) FeedVideo(state, (AVCaptureVideoDataOutput *)output, image, time, duration);
        else if ([output isKindOfClass:AVCaptureMetadataOutput.class] && codes.count) FeedCodes(state, (AVCaptureMetadataOutput *)output, codes, time, duration);
    }
}

// The session's link to the host while it runs: dialled again every second while there is none.
static void Run(ATSession *state) {
    NSString *address = Address();
    while (state.running) {
        int link = Dial(address);
        if (link < 0) {
            if (!state.warned) Say(@"no camera host at %@ yet; trying every second", address);
            state.warned = YES;
            usleep(1000000);
            continue;
        }
        @synchronized (state) { state.link = link; }
        Say(@"camera host at %@", address);
        Send(state, @{@"hello": @"attrapp-camera", @"version": @1, @"app": NSBundle.mainBundle.bundleIdentifier ?: @"?", @"pid": @(getpid())});
        Send(state, @{@"start": StartOf(state)});
        while (state.running) {
            uint32_t length = 0;
            uint8_t kind = 0;
            if (!ReadAll(link, &length, 4) || !ReadAll(link, &kind, 1)) break;
            length = ntohl(length);
            if (length < 1 || length > 64 * 1024 * 1024) break;
            NSMutableData *body = [NSMutableData dataWithLength:length - 1];
            if (!ReadAll(link, body.mutableBytes, body.length)) break;
            if (kind == 'J') {
                NSDictionary *message = [NSJSONSerialization JSONObjectWithData:body options:0 error:nil];
                if (message[@"hello"]) Say(@"host says %@", message);
            } else if (kind == 'F' && body.length > 4) {
                uint32_t headerLength = 0;
                memcpy(&headerLength, body.bytes, 4);
                headerLength = ntohl(headerLength);
                if (4 + (NSUInteger)headerLength > body.length) break;
                NSDictionary *header = [NSJSONSerialization JSONObjectWithData:[body subdataWithRange:NSMakeRange(4, headerLength)] options:0 error:nil];
                @autoreleasepool {
                    Picture(state, [header isKindOfClass:NSDictionary.class] ? header : @{},
                            [body subdataWithRange:NSMakeRange(4 + headerLength, body.length - 4 - headerLength)]);
                }
            }
        }
        @synchronized (state) {
            state.link = -1;
            close(link);
        }
        if (state.running) Say(@"the camera host went away; dialling again");
    }
}

#pragma mark - AVFoundation's methods, while a session has a camera

static IMP Replace(Class class, SEL selector, IMP replacement) {
    Method method = class_getInstanceMethod(class, selector);
    if (!method) {
        Say(@"%@ has no %@ here; left as it is", class, NSStringFromSelector(selector));
        return NULL;
    }
    // Added to the class itself first, so that a method it inherits is replaced for it alone.
    if (class_addMethod(class, selector, replacement, method_getTypeEncoding(method))) return method_getImplementation(method);
    return method_setImplementation(method, replacement);
}

static IMP ReplaceClassMethod(Class class, SEL selector, IMP replacement) {
    return Replace(object_getClass(class), selector, replacement);
}

// AVCaptureDevice's class methods.

static IMP originalDefaultDevice, originalDefaultDeviceOfType, originalDevices, originalDevicesWithMediaType, originalStatus, originalRequestAccess;

static AVCaptureDevice *DefaultDevice(Class class, SEL selector, AVMediaType type) {
    if ([type isEqualToString:AVMediaTypeVideo]) return Back;
    return ((AVCaptureDevice *(*)(Class, SEL, AVMediaType))originalDefaultDevice)(class, selector, type);
}

static AVCaptureDevice *DefaultDeviceOfType(Class class, SEL selector, AVCaptureDeviceType deviceType, AVMediaType type, AVCaptureDevicePosition position) {
    if ([deviceType isEqualToString:AVCaptureDeviceTypeBuiltInWideAngleCamera] && (!type || [type isEqualToString:AVMediaTypeVideo]))
        return position == AVCaptureDevicePositionFront ? Front : Back;
    return ((AVCaptureDevice *(*)(Class, SEL, AVCaptureDeviceType, AVMediaType, AVCaptureDevicePosition))originalDefaultDeviceOfType)(class, selector, deviceType, type, position);
}

static NSArray<AVCaptureDevice *> *Devices(Class class, SEL selector) {
    NSArray<AVCaptureDevice *> *others = ((NSArray *(*)(Class, SEL))originalDevices)(class, selector) ?: @[];
    return [@[Back, Front] arrayByAddingObjectsFromArray:others];
}

static NSArray<AVCaptureDevice *> *DevicesWithMediaType(Class class, SEL selector, AVMediaType type) {
    if ([type isEqualToString:AVMediaTypeVideo]) return @[Back, Front];
    return ((NSArray *(*)(Class, SEL, AVMediaType))originalDevicesWithMediaType)(class, selector, type);
}

static AVAuthorizationStatus Status(Class class, SEL selector, AVMediaType type) {
    if ([type isEqualToString:AVMediaTypeVideo]) return Access();
    return ((AVAuthorizationStatus (*)(Class, SEL, AVMediaType))originalStatus)(class, selector, type);
}

static void RequestAccess(Class class, SEL selector, AVMediaType type, void (^handler)(BOOL)) {
    if (![type isEqualToString:AVMediaTypeVideo]) {
        ((void (*)(Class, SEL, AVMediaType, void (^)(BOOL)))originalRequestAccess)(class, selector, type, handler);
        return;
    }
    BOOL granted = Access() == AVAuthorizationStatusAuthorized;
    Say(@"the app asked for the camera; %@", granted ? @"granted" : @"not granted (ATTRAPP_CAMERA_ACCESS)");
    if (handler) dispatch_async(dispatch_get_global_queue(QOS_CLASS_USER_INITIATED, 0), ^{ handler(granted); });
}

// AVCaptureDeviceDiscoverySession.

static IMP originalDiscovery, originalDiscoveredDevices;

static AVCaptureDeviceDiscoverySession *Discovery(Class class, SEL selector, NSArray<AVCaptureDeviceType> *types, AVMediaType type, AVCaptureDevicePosition position) {
    AVCaptureDeviceDiscoverySession *discovery = ((id (*)(Class, SEL, NSArray *, AVMediaType, AVCaptureDevicePosition))originalDiscovery)(class, selector, types, type, position);
    if (discovery) objc_setAssociatedObject(discovery, &DiscoveryKey, @[types ?: @[], type ?: @"", @(position)], OBJC_ASSOCIATION_RETAIN);
    return discovery;
}

static NSArray<AVCaptureDevice *> *DiscoveredDevices(AVCaptureDeviceDiscoverySession *discovery, SEL selector) {
    NSArray<AVCaptureDevice *> *found = ((NSArray *(*)(id, SEL))originalDiscoveredDevices)(discovery, selector) ?: @[];
    NSArray *asked = objc_getAssociatedObject(discovery, &DiscoveryKey);
    if (!asked) return found;
    NSArray<AVCaptureDeviceType> *types = asked[0];
    NSString *type = asked[1];
    AVCaptureDevicePosition position = [asked[2] integerValue];
    if (![types containsObject:AVCaptureDeviceTypeBuiltInWideAngleCamera] || (type.length && ![type isEqualToString:AVMediaTypeVideo])) return found;
    NSMutableArray<AVCaptureDevice *> *devices = [NSMutableArray array];
    if (position != AVCaptureDevicePositionFront) [devices addObject:Back];
    if (position != AVCaptureDevicePositionBack) [devices addObject:Front];
    return [devices arrayByAddingObjectsFromArray:found];
}

// AVCaptureDeviceInput.

static IMP originalInputWithDevice, originalInitWithDevice;

static id InputWithDevice(Class class, SEL selector, AVCaptureDevice *device, NSError **error) {
    if ([device isKindOfClass:ATCameraDevice.class]) return [ATCameraInput with:(ATCameraDevice *)device];
    return ((id (*)(Class, SEL, AVCaptureDevice *, NSError **))originalInputWithDevice)(class, selector, device, error);
}

// An init: it takes the object it is sent to and gives back the one it makes, as ARC's rules for inits say; written
// as a plain function it gave back one too few, and the input was freed while its session held it (camera-run-2).
typedef id (*DeviceInit)(id NS_RELEASES_ARGUMENT, SEL, AVCaptureDevice *, NSError **) NS_RETURNS_RETAINED;
static id InitWithDevice(id NS_RELEASES_ARGUMENT input, SEL selector, AVCaptureDevice *device, NSError **error) NS_RETURNS_RETAINED;
static id InitWithDevice(id NS_RELEASES_ARGUMENT input, SEL selector, AVCaptureDevice *device, NSError **error) {
    if ([device isKindOfClass:ATCameraDevice.class]) {
        (void)CFBridgingRetain(input);               // AVFoundation's input, never initialized: kept, not deallocated half made
        return [ATCameraInput with:(ATCameraDevice *)device];
    }
    return ((DeviceInit)originalInitWithDevice)(input, selector, device, error);
}

// AVCaptureSession.

static IMP originalCanAddInput, originalAddInput, originalRemoveInput, originalInputs, originalCanAddOutput, originalAddOutput, originalRemoveOutput,
    originalOutputs, originalStart, originalStop, originalIsRunning, originalSetPreset, originalPreset, originalCanSetPreset, originalIsInterrupted;

static BOOL CanAddInput(AVCaptureSession *session, SEL selector, AVCaptureInput *input) {
    if ([input isKindOfClass:ATCameraInput.class]) return StateOf(session).input == nil;
    return ((BOOL (*)(id, SEL, id))originalCanAddInput)(session, selector, input);
}

static void AddInput(AVCaptureSession *session, SEL selector, AVCaptureInput *input) {
    if (![input isKindOfClass:ATCameraInput.class]) {
        ((void (*)(id, SEL, id))originalAddInput)(session, selector, input);
        return;
    }
    ATSession *state = StateOf(session);
    [session willChangeValueForKey:@"inputs"];
    state.input = (ATCameraInput *)input;
    [session didChangeValueForKey:@"inputs"];
    Say(@"the %@ is in a session", input.description);
    if (state.running) Send(state, @{@"start": StartOf(state)});
}

static void RemoveInput(AVCaptureSession *session, SEL selector, AVCaptureInput *input) {
    ATSession *state = StateOf(session);
    if (input && input == state.input) {
        [session willChangeValueForKey:@"inputs"];
        state.input = nil;
        [session didChangeValueForKey:@"inputs"];
        return;
    }
    ((void (*)(id, SEL, id))originalRemoveInput)(session, selector, input);
}

static NSArray<AVCaptureInput *> *Inputs(AVCaptureSession *session, SEL selector) {
    NSArray<AVCaptureInput *> *inputs = ((NSArray *(*)(id, SEL))originalInputs)(session, selector) ?: @[];
    ATCameraInput *camera = StateOf(session).input;
    return camera ? [inputs arrayByAddingObject:camera] : inputs;
}

static BOOL CanAddOutput(AVCaptureSession *session, SEL selector, AVCaptureOutput *output) {
    if (((BOOL (*)(id, SEL, id))originalCanAddOutput)(session, selector, output)) return YES;
    ATSession *state = StateOf(session);
    @synchronized (state.outputs) {
        return ![state.outputs containsObject:output];
    }
}

static void AddOutput(AVCaptureSession *session, SEL selector, AVCaptureOutput *output) {
    ATSession *state = StateOf(session);
    @try {
        ((void (*)(id, SEL, id))originalAddOutput)(session, selector, output);
    } @catch (NSException *exception) {
        Say(@"AVFoundation would not add %@ (%@); the library keeps it", output.class, exception.reason);
    }
    NSArray<AVCaptureOutput *> *taken = ((NSArray *(*)(id, SEL))originalOutputs)(session, @selector(outputs)) ?: @[];
    @synchronized (state.outputs) {
        if (![taken containsObject:output] && ![state.outputs containsObject:output]) [state.outputs addObject:output];
    }
    Remember(output, &OutputKey, state);
}

static void RemoveOutput(AVCaptureSession *session, SEL selector, AVCaptureOutput *output) {
    ATSession *state = StateOf(session);
    @synchronized (state.outputs) {
        if ([state.outputs containsObject:output]) {
            [state.outputs removeObject:output];
            return;
        }
    }
    ((void (*)(id, SEL, id))originalRemoveOutput)(session, selector, output);
}

static NSArray<AVCaptureOutput *> *Outputs(AVCaptureSession *session, SEL selector) {
    NSArray<AVCaptureOutput *> *outputs = ((NSArray *(*)(id, SEL))originalOutputs)(session, selector) ?: @[];
    ATSession *state = StateOf(session);
    @synchronized (state.outputs) {
        return state.outputs.count ? [outputs arrayByAddingObjectsFromArray:state.outputs] : outputs;
    }
}

static void Start(AVCaptureSession *session, SEL selector) {
    ATSession *state = StateOf(session);
    if (!state.input) {
        ((void (*)(id, SEL))originalStart)(session, selector);
        return;
    }
    if (state.running) return;
    [session willChangeValueForKey:@"running"];
    state.running = YES;
    [session didChangeValueForKey:@"running"];
    Say(@"the session runs with the %@; pictures from %@", CameraOf(state).localizedName, Address());
    dispatch_async(state.queue, ^{ Run(state); });
    [NSNotificationCenter.defaultCenter postNotificationName:AVCaptureSessionDidStartRunningNotification object:session];
}

static void Stop(AVCaptureSession *session, SEL selector) {
    ATSession *state = StateOf(session);
    if (!state.input) {
        ((void (*)(id, SEL))originalStop)(session, selector);
        return;
    }
    if (!state.running) return;
    [session willChangeValueForKey:@"running"];
    state.running = NO;
    [session didChangeValueForKey:@"running"];
    @synchronized (state) {
        if (state.link >= 0) shutdown(state.link, SHUT_RDWR);
    }
    Say(@"the session stopped after %lu pictures", (unsigned long)state.frames);
    [NSNotificationCenter.defaultCenter postNotificationName:AVCaptureSessionDidStopRunningNotification object:session];
}

static BOOL IsRunning(AVCaptureSession *session, SEL selector) {
    ATSession *state = StateOf(session);
    return state.input ? state.running : ((BOOL (*)(id, SEL))originalIsRunning)(session, selector);
}

static void SetPreset(AVCaptureSession *session, SEL selector, AVCaptureSessionPreset preset) {
    ATSession *state = StateOf(session);
    @try {
        ((void (*)(id, SEL, id))originalSetPreset)(session, selector, preset);
    } @catch (NSException *exception) {
        if (!state.input) @throw;
    }
    state.preset = preset;
    if (state.running) Send(state, @{@"start": StartOf(state)});
}

static AVCaptureSessionPreset Preset(AVCaptureSession *session, SEL selector) {
    return StateOf(session).preset ?: ((AVCaptureSessionPreset (*)(id, SEL))originalPreset)(session, selector);
}

static BOOL CanSetPreset(AVCaptureSession *session, SEL selector, AVCaptureSessionPreset preset) {
    return StateOf(session).input != nil || ((BOOL (*)(id, SEL, id))originalCanSetPreset)(session, selector, preset);
}

static BOOL IsInterrupted(AVCaptureSession *session, SEL selector) {
    return StateOf(session).input ? NO : ((BOOL (*)(id, SEL))originalIsInterrupted)(session, selector);
}

// AVCaptureOutput and its kinds.

static IMP originalConnections, originalConnectionWithType, originalSetVideoSettings, originalVideoSettings, originalPixelFormats,
    originalAvailableTypes, originalSetTypes, originalTypes, originalCapture, originalCodecs, originalFileTypes, originalFlashModes;

static NSArray<AVCaptureConnection *> *Connections(AVCaptureOutput *output, SEL selector) {
    ATSession *state = CameraSessionOfOutput(output);
    if (state) return @[ConnectionOfOutput(output, state)];
    return ((NSArray *(*)(id, SEL))originalConnections)(output, selector);
}

static AVCaptureConnection *ConnectionWithType(AVCaptureOutput *output, SEL selector, AVMediaType type) {
    ATSession *state = CameraSessionOfOutput(output);
    if (state && ([type isEqualToString:AVMediaTypeVideo] || [type isEqualToString:AVMediaTypeMetadataObject])) return ConnectionOfOutput(output, state);
    return ((AVCaptureConnection *(*)(id, SEL, AVMediaType))originalConnectionWithType)(output, selector, type);
}

static void SetVideoSettings(AVCaptureVideoDataOutput *output, SEL selector, NSDictionary *settings) {
    @try {
        ((void (*)(id, SEL, id))originalSetVideoSettings)(output, selector, settings);
    } @catch (NSException *exception) {
        Say(@"AVFoundation would not take the video settings (%@); the library keeps them", exception.reason);
    }
    objc_setAssociatedObject(output, &SettingsKey, settings, OBJC_ASSOCIATION_COPY);
}

static NSDictionary *VideoSettings(AVCaptureVideoDataOutput *output, SEL selector) {
    NSDictionary *kept = objc_getAssociatedObject(output, &SettingsKey);
    if (kept) return kept;
    @try {
        return ((NSDictionary *(*)(id, SEL))originalVideoSettings)(output, selector);
    } @catch (NSException *exception) {
        return @{(id)kCVPixelBufferPixelFormatTypeKey: @(kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange)};
    }
}

static NSArray<NSNumber *> *PixelFormats(AVCaptureVideoDataOutput *output, SEL selector) {
    if (CameraSessionOfOutput(output))
        return @[@(kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange), @(kCVPixelFormatType_420YpCbCr8BiPlanarFullRange), @(kCVPixelFormatType_32BGRA)];
    return ((NSArray *(*)(id, SEL))originalPixelFormats)(output, selector);
}

static NSArray<AVMetadataObjectType> *AvailableTypes(AVCaptureMetadataOutput *output, SEL selector) {
    if (CameraSessionOfOutput(output)) return CodeTypes();
    return ((NSArray *(*)(id, SEL))originalAvailableTypes)(output, selector);
}

static void SetTypes(AVCaptureMetadataOutput *output, SEL selector, NSArray<AVMetadataObjectType> *types) {
    ATSession *state = CameraSessionOfOutput(output);
    if (!state) {
        ((void (*)(id, SEL, id))originalSetTypes)(output, selector, types);
        return;
    }
    for (AVMetadataObjectType type in types)
        if (![CodeTypes() containsObject:type])
            [NSException raise:NSInvalidArgumentException format:@"*** -[AVCaptureMetadataOutput setMetadataObjectTypes:] Unsupported type found - use -availableMetadataObjectTypes"];
    objc_setAssociatedObject(output, &TypesKey, [types copy] ?: @[], OBJC_ASSOCIATION_RETAIN);
    Say(@"the app reads %@", [types componentsJoinedByString:@", "]);
    if (state.running) Send(state, @{@"codes": CodesWanted(state)});
}

static NSArray<AVMetadataObjectType> *Types(AVCaptureMetadataOutput *output, SEL selector) {
    return TypesOf(output) ?: ((NSArray *(*)(id, SEL))originalTypes)(output, selector);
}

static NSData *JPEGOf(CGImageRef image) {
    NSMutableData *data = [NSMutableData data];
    CGImageDestinationRef destination = CGImageDestinationCreateWithData((__bridge CFMutableDataRef)data, CFSTR("public.jpeg"), 1, NULL);
    if (!destination) return nil;
    CGImageDestinationAddImage(destination, image, (__bridge CFDictionaryRef)@{(id)kCGImageDestinationLossyCompressionQuality: @0.9, (id)kCGImagePropertyOrientation: @1});
    BOOL done = CGImageDestinationFinalize(destination);
    CFRelease(destination);
    return done ? data : nil;
}

static void Capture(AVCapturePhotoOutput *output, SEL selector, AVCapturePhotoSettings *settings, id<AVCapturePhotoCaptureDelegate> delegate) {
    ATSession *state = CameraSessionOfOutput(output);
    if (!state) {
        ((void (*)(id, SEL, id, id))originalCapture)(output, selector, settings, delegate);
        return;
    }
    static dispatch_queue_t photos;
    static dispatch_once_t once;
    dispatch_once(&once, ^{ photos = dispatch_queue_create("attrapp-camera.photos", DISPATCH_QUEUE_SERIAL); });
    dispatch_async(photos, ^{
        // The latest picture; a session that has only just started may wait a little for its first.
        for (int tries = 0; !state.latest && state.running && tries < 50; tries++) usleep(100000);
        id latest = state.latest;
        CGImageRef image = (__bridge CGImageRef)latest;
        NSError *error = image ? nil : [NSError errorWithDomain:AVFoundationErrorDomain code:AVErrorSessionNotRunning userInfo:nil];
        CMVideoDimensions size = {image ? (int32_t)CGImageGetWidth(image) : 0, image ? (int32_t)CGImageGetHeight(image) : 0};
        ATResolvedPhotoSettings *resolved = [ATResolvedPhotoSettings for:settings dimensions:size flash:NO];
        if ([delegate respondsToSelector:@selector(captureOutput:willBeginCaptureForResolvedSettings:)])
            [delegate captureOutput:output willBeginCaptureForResolvedSettings:resolved];
        if ([delegate respondsToSelector:@selector(captureOutput:willCapturePhotoForResolvedSettings:)])
            [delegate captureOutput:output willCapturePhotoForResolvedSettings:resolved];
        if ([delegate respondsToSelector:@selector(captureOutput:didCapturePhotoForResolvedSettings:)])
            [delegate captureOutput:output didCapturePhotoForResolvedSettings:resolved];
        if ([delegate respondsToSelector:@selector(captureOutput:didFinishProcessingPhoto:error:)]) {
            ATCapturePhoto *photo = [ATCapturePhoto of:image data:image ? JPEGOf(image) : nil settings:resolved];
            [delegate captureOutput:output didFinishProcessingPhoto:photo error:error];
        }
        if ([delegate respondsToSelector:@selector(captureOutput:didFinishCaptureForResolvedSettings:error:)])
            [delegate captureOutput:output didFinishCaptureForResolvedSettings:resolved error:error];
        Say(@"a photo, %d x %d", size.width, size.height);
    });
}

static NSArray *Codecs(AVCapturePhotoOutput *output, SEL selector) {
    if (CameraSessionOfOutput(output)) return @[AVVideoCodecTypeHEVC, AVVideoCodecTypeJPEG];
    return ((NSArray *(*)(id, SEL))originalCodecs)(output, selector);
}

static NSArray *FileTypes(AVCapturePhotoOutput *output, SEL selector) {
    if (CameraSessionOfOutput(output)) return @[AVFileTypeHEIC, AVFileTypeJPEG];
    return ((NSArray *(*)(id, SEL))originalFileTypes)(output, selector);
}

static NSArray *FlashModes(AVCapturePhotoOutput *output, SEL selector) {
    ATSession *state = CameraSessionOfOutput(output);
    if (state) return CameraOf(state).hasFlash ? @[@(AVCaptureFlashModeOff), @(AVCaptureFlashModeOn), @(AVCaptureFlashModeAuto)] : @[@(AVCaptureFlashModeOff)];
    return ((NSArray *(*)(id, SEL))originalFlashModes)(output, selector);
}

// AVCaptureVideoPreviewLayer.

static IMP originalLayerWithSession, originalLayerWithSessionNoConnection, originalLayerInit, originalLayerInitNoConnection, originalSetSession,
    originalSetSessionNoConnection, originalLayerConnection,
    originalPreviewing, originalPointOfInterest, originalPointForPointOfInterest, originalRectOfInterest, originalRectForRectOfInterest, originalTransformed;

static void Watch(AVCaptureVideoPreviewLayer *layer, AVCaptureSession *session) {
    if (!session) return;
    ATSession *state = StateOf(session);
    [state.layers addObject:layer];
    Remember(layer, &LayerKey, state);
    if (state.latest) Show(state, state.latest);
}

static id LayerWithSession(Class class, SEL selector, AVCaptureSession *session) {
    AVCaptureVideoPreviewLayer *layer = ((id (*)(Class, SEL, id))originalLayerWithSession)(class, selector, session);
    Watch(layer, session);
    return layer;
}

static id LayerWithSessionNoConnection(Class class, SEL selector, AVCaptureSession *session) {
    AVCaptureVideoPreviewLayer *layer = ((id (*)(Class, SEL, id))originalLayerWithSessionNoConnection)(class, selector, session);
    Watch(layer, session);
    return layer;
}

typedef id (*LayerInitializer)(id NS_RELEASES_ARGUMENT, SEL, AVCaptureSession *) NS_RETURNS_RETAINED;
static id LayerInit(id NS_RELEASES_ARGUMENT layer, SEL selector, AVCaptureSession *session) NS_RETURNS_RETAINED;
static id LayerInit(id NS_RELEASES_ARGUMENT layer, SEL selector, AVCaptureSession *session) {
    id made = ((LayerInitializer)originalLayerInit)(layer, selector, session);
    Watch(made, session);
    return made;
}

static id LayerInitNoConnection(id NS_RELEASES_ARGUMENT layer, SEL selector, AVCaptureSession *session) NS_RETURNS_RETAINED;
static id LayerInitNoConnection(id NS_RELEASES_ARGUMENT layer, SEL selector, AVCaptureSession *session) {
    id made = ((LayerInitializer)originalLayerInitNoConnection)(layer, selector, session);
    Watch(made, session);
    return made;
}

static void SetSession(AVCaptureVideoPreviewLayer *layer, SEL selector, AVCaptureSession *session) {
    ((void (*)(id, SEL, id))originalSetSession)(layer, selector, session);
    Watch(layer, session);
}

static void SetSessionNoConnection(AVCaptureVideoPreviewLayer *layer, SEL selector, AVCaptureSession *session) {
    ((void (*)(id, SEL, id))originalSetSessionNoConnection)(layer, selector, session);
    Watch(layer, session);
}

static AVCaptureConnection *LayerConnection(AVCaptureVideoPreviewLayer *layer, SEL selector) {
    ATSession *state = CameraSessionOfLayer(layer);
    return state ? ConnectionOfLayer(layer, state) : ((AVCaptureConnection *(*)(id, SEL))originalLayerConnection)(layer, selector);
}

static BOOL Previewing(AVCaptureVideoPreviewLayer *layer, SEL selector) {
    ATSession *state = CameraSessionOfLayer(layer);
    return state ? state.running : ((BOOL (*)(id, SEL))originalPreviewing)(layer, selector);
}

static CGPoint PointOfInterest(AVCaptureVideoPreviewLayer *layer, SEL selector, CGPoint point) {
    ATSession *state = CameraSessionOfLayer(layer);
    return state ? SensorPointOfLayerPoint(point, layer, state) : ((CGPoint (*)(id, SEL, CGPoint))originalPointOfInterest)(layer, selector, point);
}

static CGPoint PointForPointOfInterest(AVCaptureVideoPreviewLayer *layer, SEL selector, CGPoint point) {
    ATSession *state = CameraSessionOfLayer(layer);
    return state ? LayerPointOf(point, layer, state) : ((CGPoint (*)(id, SEL, CGPoint))originalPointForPointOfInterest)(layer, selector, point);
}

static CGRect RectOfInterest(AVCaptureVideoPreviewLayer *layer, SEL selector, CGRect rect) {
    ATSession *state = CameraSessionOfLayer(layer);
    if (!state) return ((CGRect (*)(id, SEL, CGRect))originalRectOfInterest)(layer, selector, rect);
    return RectAround(SensorPointOfLayerPoint(rect.origin, layer, state),
                      SensorPointOfLayerPoint(CGPointMake(CGRectGetMaxX(rect), CGRectGetMaxY(rect)), layer, state));
}

static CGRect RectForRectOfInterest(AVCaptureVideoPreviewLayer *layer, SEL selector, CGRect rect) {
    ATSession *state = CameraSessionOfLayer(layer);
    if (!state) return ((CGRect (*)(id, SEL, CGRect))originalRectForRectOfInterest)(layer, selector, rect);
    return RectAround(LayerPointOf(rect.origin, layer, state), LayerPointOf(CGPointMake(CGRectGetMaxX(rect), CGRectGetMaxY(rect)), layer, state));
}

static AVMetadataObject *Transformed(AVCaptureVideoPreviewLayer *layer, SEL selector, AVMetadataObject *object) {
    ATSession *state = CameraSessionOfLayer(layer);
    if (!state || ![object isKindOfClass:ATCodeObject.class])
        return ((AVMetadataObject *(*)(id, SEL, id))originalTransformed)(layer, selector, object);
    ATCodeObject *code = (ATCodeObject *)object;
    NSMutableArray<NSValue *> *corners = [NSMutableArray array];
    for (NSValue *corner in code.points) [corners addObject:[NSValue valueWithCGPoint:LayerPointOf(corner.CGPointValue, layer, state)]];
    return [ATCodeObject code:code.type string:code.stringValue corners:corners time:code.time duration:code.duration];
}

#pragma mark - In place

__attribute__((constructor)) static void TakeTheCamera(void) {
    @autoreleasepool {
        Back = [ATCameraDevice at:AVCaptureDevicePositionBack];
        Front = [ATCameraDevice at:AVCaptureDevicePositionFront];

        Class device = AVCaptureDevice.class;
        originalDefaultDevice = ReplaceClassMethod(device, @selector(defaultDeviceWithMediaType:), (IMP)DefaultDevice);
        originalDefaultDeviceOfType = ReplaceClassMethod(device, @selector(defaultDeviceWithDeviceType:mediaType:position:), (IMP)DefaultDeviceOfType);
        originalDevices = ReplaceClassMethod(device, @selector(devices), (IMP)Devices);
        originalDevicesWithMediaType = ReplaceClassMethod(device, @selector(devicesWithMediaType:), (IMP)DevicesWithMediaType);
        originalStatus = ReplaceClassMethod(device, @selector(authorizationStatusForMediaType:), (IMP)Status);
        originalRequestAccess = ReplaceClassMethod(device, @selector(requestAccessForMediaType:completionHandler:), (IMP)RequestAccess);

        Class discovery = AVCaptureDeviceDiscoverySession.class;
        originalDiscovery = ReplaceClassMethod(discovery, @selector(discoverySessionWithDeviceTypes:mediaType:position:), (IMP)Discovery);
        originalDiscoveredDevices = Replace(discovery, @selector(devices), (IMP)DiscoveredDevices);

        Class input = AVCaptureDeviceInput.class;
        originalInputWithDevice = ReplaceClassMethod(input, @selector(deviceInputWithDevice:error:), (IMP)InputWithDevice);
        originalInitWithDevice = Replace(input, @selector(initWithDevice:error:), (IMP)InitWithDevice);

        Class session = AVCaptureSession.class;
        originalCanAddInput = Replace(session, @selector(canAddInput:), (IMP)CanAddInput);
        originalAddInput = Replace(session, @selector(addInput:), (IMP)AddInput);
        originalRemoveInput = Replace(session, @selector(removeInput:), (IMP)RemoveInput);
        originalInputs = Replace(session, @selector(inputs), (IMP)Inputs);
        originalCanAddOutput = Replace(session, @selector(canAddOutput:), (IMP)CanAddOutput);
        originalAddOutput = Replace(session, @selector(addOutput:), (IMP)AddOutput);
        originalRemoveOutput = Replace(session, @selector(removeOutput:), (IMP)RemoveOutput);
        originalOutputs = Replace(session, @selector(outputs), (IMP)Outputs);
        originalStart = Replace(session, @selector(startRunning), (IMP)Start);
        originalStop = Replace(session, @selector(stopRunning), (IMP)Stop);
        originalIsRunning = Replace(session, @selector(isRunning), (IMP)IsRunning);
        originalSetPreset = Replace(session, @selector(setSessionPreset:), (IMP)SetPreset);
        originalPreset = Replace(session, @selector(sessionPreset), (IMP)Preset);
        originalCanSetPreset = Replace(session, @selector(canSetSessionPreset:), (IMP)CanSetPreset);
        originalIsInterrupted = Replace(session, @selector(isInterrupted), (IMP)IsInterrupted);

        Class output = AVCaptureOutput.class;
        originalConnections = Replace(output, @selector(connections), (IMP)Connections);
        originalConnectionWithType = Replace(output, @selector(connectionWithMediaType:), (IMP)ConnectionWithType);
        Class video = AVCaptureVideoDataOutput.class;
        originalSetVideoSettings = Replace(video, @selector(setVideoSettings:), (IMP)SetVideoSettings);
        originalVideoSettings = Replace(video, @selector(videoSettings), (IMP)VideoSettings);
        originalPixelFormats = Replace(video, @selector(availableVideoCVPixelFormatTypes), (IMP)PixelFormats);
        Class metadata = AVCaptureMetadataOutput.class;
        originalAvailableTypes = Replace(metadata, @selector(availableMetadataObjectTypes), (IMP)AvailableTypes);
        originalSetTypes = Replace(metadata, @selector(setMetadataObjectTypes:), (IMP)SetTypes);
        originalTypes = Replace(metadata, @selector(metadataObjectTypes), (IMP)Types);
        Class photo = AVCapturePhotoOutput.class;
        originalCapture = Replace(photo, @selector(capturePhotoWithSettings:delegate:), (IMP)Capture);
        originalCodecs = Replace(photo, @selector(availablePhotoCodecTypes), (IMP)Codecs);
        originalFileTypes = Replace(photo, @selector(availablePhotoFileTypes), (IMP)FileTypes);
        originalFlashModes = Replace(photo, @selector(supportedFlashModes), (IMP)FlashModes);

        Class layer = AVCaptureVideoPreviewLayer.class;
        originalLayerWithSession = ReplaceClassMethod(layer, @selector(layerWithSession:), (IMP)LayerWithSession);
        originalLayerWithSessionNoConnection = ReplaceClassMethod(layer, @selector(layerWithSessionWithNoConnection:), (IMP)LayerWithSessionNoConnection);
        originalLayerInit = Replace(layer, @selector(initWithSession:), (IMP)LayerInit);
        originalLayerInitNoConnection = Replace(layer, @selector(initWithSessionWithNoConnection:), (IMP)LayerInitNoConnection);
        originalSetSession = Replace(layer, @selector(setSession:), (IMP)SetSession);
        originalSetSessionNoConnection = Replace(layer, @selector(setSessionWithNoConnection:), (IMP)SetSessionNoConnection);
        originalLayerConnection = Replace(layer, @selector(connection), (IMP)LayerConnection);
        originalPreviewing = Replace(layer, @selector(isPreviewing), (IMP)Previewing);
        originalPointOfInterest = Replace(layer, @selector(captureDevicePointOfInterestForPoint:), (IMP)PointOfInterest);
        originalPointForPointOfInterest = Replace(layer, @selector(pointForCaptureDevicePointOfInterest:), (IMP)PointForPointOfInterest);
        originalRectOfInterest = Replace(layer, @selector(metadataOutputRectOfInterestForRect:), (IMP)RectOfInterest);
        originalRectForRectOfInterest = Replace(layer, @selector(rectForMetadataOutputRectOfInterest:), (IMP)RectForRectOfInterest);
        originalTransformed = Replace(layer, @selector(transformedMetadataObjectForMetadataObject:), (IMP)Transformed);

        Say(@"a back and a front camera in place; pictures from %@ (ATTRAPP_CAMERA)", Address());
    }
}
