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
// Where attrapp's audio library is in the app too, the library also hands AVFoundation a phone's microphone, which
// hears what that library's microphone hears (TODO T49): sound for audio data outputs and movies. Without it a
// Simulator has no microphone for AVFoundation, and the library offers none, since recording would reach the Mac's.
//
// Orientation is as on an iPhone held upright. The host sends each picture as it would be seen upright. A video data
// output gets it as the sensor holds it, on its side (a connection's rotation angle 0; 90 gives it upright), and a
// code's bounds and corners are in the sensor's space, as AVFoundation gives them. The preview layer shows it
// upright, mirrored for the front camera. A photo is the latest picture as the sensor holds it too, its connection's
// turn and mirroring written as its Exif orientation, as AVFoundation's photo output gives it ("In the
// AVCapturePhotoOutput, orientation is handled using Exif tags", AVCaptureSession.h): HEIC or JPEG data, or uncompressed.
#import <AVFoundation/AVFoundation.h>
#import <AudioToolbox/AudioToolbox.h>
#import <CoreMedia/CoreMedia.h>
#import <CoreVideo/CoreVideo.h>
#import <ImageIO/ImageIO.h>
#import <QuartzCore/QuartzCore.h>
#import <UIKit/UIKit.h>
#import <VideoToolbox/VideoToolbox.h>
#import <objc/message.h>
#import <objc/runtime.h>
#include <dlfcn.h>
#include <netdb.h>
#include <netinet/in.h>
#include <netinet/tcp.h>
#include <stdatomic.h>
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

// The answer to the camera question is the device's own, as on a phone: TCC keeps it, and the device's tccd asks the
// person through SpringBoard's alert service, which the almost-empty device's home-screen process holds. Only where
// ATTRAPP_CAMERA_ACCESS gives an answer (authorized, denied or restricted) does the library give that one itself, and
// tccd is not asked.
static BOOL GivenAccess(AVAuthorizationStatus *status) {
    const char *given = getenv("ATTRAPP_CAMERA_ACCESS");
    if (!given || !*given) return NO;
    *status = !strcmp(given, "denied")       ? AVAuthorizationStatusDenied
              : !strcmp(given, "restricted") ? AVAuthorizationStatusRestricted
                                             : AVAuthorizationStatusAuthorized;
    return YES;
}

static NSArray<AVMetadataObjectType> *CodeTypes(void) {
    return @[AVMetadataObjectTypeQRCode, AVMetadataObjectTypeEAN13Code, AVMetadataObjectTypeEAN8Code, AVMetadataObjectTypeUPCECode,
             AVMetadataObjectTypeCode39Code, AVMetadataObjectTypeCode39Mod43Code, AVMetadataObjectTypeCode93Code,
             AVMetadataObjectTypeCode128Code, AVMetadataObjectTypePDF417Code, AVMetadataObjectTypeAztecCode,
             AVMetadataObjectTypeInterleaved2of5Code, AVMetadataObjectTypeITF14Code, AVMetadataObjectTypeDataMatrixCode,
             AVMetadataObjectTypeCodabarCode, AVMetadataObjectTypeGS1DataBarCode, AVMetadataObjectTypeGS1DataBarExpandedCode,
             AVMetadataObjectTypeGS1DataBarLimitedCode, AVMetadataObjectTypeMicroQRCode, AVMetadataObjectTypeMicroPDF417Code];
}

// The kinds of object that attrapp's camera finds besides codes and faces, each with AVFoundation's class for it.
static NSDictionary<AVMetadataObjectType, NSString *> *BodyClasses(void) {
    return @{AVMetadataObjectTypeHumanBody: @"AVMetadataHumanBodyObject", AVMetadataObjectTypeHumanFullBody: @"AVMetadataHumanFullBodyObject",
             AVMetadataObjectTypeCatBody: @"AVMetadataCatBodyObject", AVMetadataObjectTypeDogBody: @"AVMetadataDogBodyObject",
             AVMetadataObjectTypeSalientObject: @"AVMetadataSalientObject"};
}

// What attrapp's camera finds in its pictures for a metadata output, as a phone's camera does: the codes, faces, human
// bodies, upper or whole, cats, dogs and salient objects.
static NSArray<AVMetadataObjectType> *MetadataTypes(void) {
    return [[CodeTypes() arrayByAddingObject:AVMetadataObjectTypeFace]
        arrayByAddingObjectsFromArray:@[AVMetadataObjectTypeHumanBody, AVMetadataObjectTypeHumanFullBody, AVMetadataObjectTypeCatBody,
                                        AVMetadataObjectTypeDogBody, AVMetadataObjectTypeSalientObject]];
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

// An input's port, AVFoundation's own, made by its factory (+[AVCaptureInputPort portWithInput:…], camera-views-153).
// An app connects ports to its outputs and preview layers itself in a multi-camera session.
static AVCaptureInputPort *MakePort(AVCaptureInput *input, AVMediaType type, CMFormatDescriptionRef format, AVCaptureDeviceType deviceType,
                                    AVCaptureDevicePosition position) {
    SEL factory = NSSelectorFromString(@"portWithInput:mediaType:formatDescription:enabled:sourceDeviceType:sourceDevicePosition:");
    if (![AVCaptureInputPort respondsToSelector:factory]) return nil;
    @try {
        return ((AVCaptureInputPort *(*)(Class, SEL, id, NSString *, CMFormatDescriptionRef, BOOL, NSString *, NSInteger))objc_msgSend)(
            AVCaptureInputPort.class, factory, input, type, format, YES, deviceType, position);
    } @catch (NSException *exception) {
        Say(@"AVFoundation would not make a port of %@: %@", type, exception.reason);
        return nil;
    }
}

// The ports that an input gives for a media type, a device type and a position, by AVFoundation's own rule
// (-[AVCaptureDeviceInput portsWithMediaType:sourceDeviceType:sourceDevicePosition:], camera-views-155). The type and
// the device type match where they are asked for. An unspecified position matches a port at any position, except for
// sound, where it means the microphone's port that has no position.
static NSArray<AVCaptureInputPort *> *PortsMatching(NSArray<AVCaptureInputPort *> *ports, AVMediaType type, AVCaptureDeviceType deviceType,
                                                    AVCaptureDevicePosition position) {
    NSMutableArray<AVCaptureInputPort *> *found = [NSMutableArray array];
    for (AVCaptureInputPort *port in ports) {
        if ((type && ![port.mediaType isEqual:type]) || (deviceType && ![port.sourceDeviceType isEqual:deviceType])) continue;
        AVCaptureDevicePosition wanted = (position || [type isEqual:AVMediaTypeAudio]) ? position : port.sourceDevicePosition;
        if (port.sourceDevicePosition == wanted) [found addObject:port];
    }
    return found;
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
// Both cameras at once in the formats up to 1920 wide, not in 4K. A multi-camera session will not start with a camera
// whose active format says no (-[AVCaptureMultiCamSession startRunning], camera-views-154). Which formats a phone
// takes was not compared.
- (BOOL)isMultiCamSupported { return self.dimensions.width <= 1920; }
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
    float _torchLevel;
    AVCaptureFlashMode _flash;
    AVCaptureAutoFocusRangeRestriction _restriction;
    AVCaptureColorSpace _colorSpace;
    CGPoint _focusPoint, _exposurePoint;
    BOOL _subjectArea, _smooth, _stortorget;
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
- (void)setTorchMode:(AVCaptureTorchMode)mode {
    _torch = mode;
    if (mode == AVCaptureTorchModeOn) _torchLevel = 1;
}
// The torch's level as a phone's device keeps it: full when it is turned on without one, else the level asked for,
// which -[AVCaptureFigVideoDevice setTorchModeOnWithLevel:error:] takes above 0 and up to 1, or as
// AVCaptureMaxAvailableTorchLevel, and refuses for any other or a camera without a torch. Nothing here grows hot, so
// the whole level is always there. The torch lights nothing in the host's pictures.
- (float)torchLevel { return _torch == AVCaptureTorchModeOn ? _torchLevel : 0; }
- (BOOL)setTorchModeOnWithLevel:(float)level error:(NSError **)error {
    if (![self isTorchModeSupported:AVCaptureTorchModeOn] || (level != AVCaptureMaxAvailableTorchLevel && !(level > 0 && level <= 1)))
        [NSException raise:NSInvalidArgumentException format:@"*** -[AVCaptureDevice setTorchModeOnWithLevel:error:] The passed torchLevel %f is not "
                                                              @"supported - use -isTorchModeSupported: to discover valid torch modes", level];
    self.torchMode = AVCaptureTorchModeOn;
    [self willChangeValueForKey:@"torchLevel"];
    _torchLevel = level == AVCaptureMaxAvailableTorchLevel ? 1 : level;
    [self didChangeValueForKey:@"torchLevel"];
    return YES;
}
// Both cameras have a flash, as a phone's do: the back its LED, the front the screen (Retina Flash). CameraUI offers it
// for this phone's front camera and marks it unavailable where the camera says it has none (camera-views-126). The
// pictures are the host's either way; a flash changes nothing in them. Only the back has a torch.
- (BOOL)hasFlash { return YES; }
- (BOOL)isFlashAvailable { return YES; }
- (BOOL)isFlashModeSupported:(AVCaptureFlashMode)mode { return YES; }
- (AVCaptureFlashMode)flashMode { return _flash; }
- (void)setFlashMode:(AVCaptureFlashMode)mode { _flash = mode; }
// VisionKit's document camera (DocumentCamera's ICDocCamViewController) asks its camera for "Stortorget" metadata
// without asking first whether it has any: a private property that AVFoundation's base class refuses ("Not supported
// by this device", which ended the app) and a phone's device (AVCaptureFigVideoDevice) keeps and hands its capture
// source. Kept here as there; the host's pictures carry none of that metadata.
- (BOOL)providesStortorgetMetadata { return _stortorget; }
- (void)setProvidesStortorgetMetadata:(BOOL)provides { _stortorget = provides; }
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
- (float)lensAperture { return 1.78f; }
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
    NSArray<AVCaptureInputPort *> *_ports;
}

+ (instancetype)with:(ATCameraDevice *)camera {
    ATCameraInput *input = [self alloc];
    GiveInternals(input);
    input->_camera = camera;
    return input;
}

- (AVCaptureDevice *)device { return _camera; }

// The camera's ports: its pictures, in its active format, and the objects found in them, for a metadata output.
- (NSArray<AVCaptureInputPort *> *)ports {
    @synchronized (self) {
        if (!_ports) {
            AVCaptureInputPort *video = MakePort(self, AVMediaTypeVideo, _camera.activeFormat.formatDescription, _camera.deviceType, _camera.position);
            AVCaptureInputPort *objects = MakePort(self, AVMediaTypeMetadataObject, NULL, _camera.deviceType, _camera.position);
            _ports = video && objects ? @[video, objects] : @[];
        }
        return _ports;
    }
}

- (NSArray<AVCaptureInputPort *> *)multiCamPorts { return self.ports; }
- (NSArray<AVCaptureInputPort *> *)portsWithMediaType:(AVMediaType)type sourceDeviceType:(AVCaptureDeviceType)deviceType
                                 sourceDevicePosition:(AVCaptureDevicePosition)position {
    return PortsMatching(self.ports, type, deviceType, position);
}
- (NSString *)description { return [NSString stringWithFormat:@"<ATCameraInput %p: %@ (attrapp's)>", self, _camera.localizedName]; }
@end

// The microphone's sound as its outputs get it: 16-bit PCM, one channel, at 48 kHz.
static AudioStreamBasicDescription HeardFormat(void) {
    return (AudioStreamBasicDescription){.mSampleRate = 48000, .mFormatID = kAudioFormatLinearPCM,
                                         .mFormatFlags = kLinearPCMFormatFlagIsSignedInteger | kLinearPCMFormatFlagIsPacked, .mBytesPerPacket = 2,
                                         .mFramesPerPacket = 1, .mBytesPerFrame = 2, .mChannelsPerFrame = 1, .mBitsPerChannel = 16};
}

static CMAudioFormatDescriptionRef HeardDescription(void) {
    static CMAudioFormatDescriptionRef description;              // kept for the process's life
    static dispatch_once_t once;
    dispatch_once(&once, ^{
        AudioStreamBasicDescription format = HeardFormat();
        CMAudioFormatDescriptionCreate(NULL, &format, 0, NULL, 0, NULL, NULL, &description);
    });
    return description;
}

@interface ATAudioFormat : AVCaptureDeviceFormat
@end

@implementation ATAudioFormat
- (AVMediaType)mediaType { return AVMediaTypeAudio; }
- (CMFormatDescriptionRef)formatDescription { return HeardDescription(); }
- (NSString *)description { return [NSString stringWithFormat:@"<ATAudioFormat %p: PCM, 48 kHz, 1 channel (attrapp's)>", self]; }
@end

@interface ATMicrophone : AVCaptureDevice
@end

@implementation ATMicrophone {
    ATAudioFormat *_format;
}

+ (instancetype)make {
    ATMicrophone *microphone = [self alloc];
    GiveInternals(microphone);
    microphone->_format = [ATAudioFormat alloc];
    GiveInternals(microphone->_format);
    return microphone;
}

- (NSString *)uniqueID { return @"com.apple.avfoundation.avcapturedevice.built-in_audio:0"; }
- (NSString *)modelID { return @"com.apple.avfoundation.avcapturedevice.built-in_audio"; }
- (NSString *)localizedName { return @"iPhone Microphone"; }
- (NSString *)manufacturer { return @"Apple Inc."; }
- (AVCaptureDeviceType)deviceType { return AVCaptureDeviceTypeMicrophone; }
- (AVCaptureDevicePosition)position { return AVCaptureDevicePositionUnspecified; }
- (BOOL)hasMediaType:(AVMediaType)mediaType { return [mediaType isEqualToString:AVMediaTypeAudio]; }
- (BOOL)supportsAVCaptureSessionPreset:(AVCaptureSessionPreset)preset { return YES; }
- (BOOL)isConnected { return YES; }
- (BOOL)isSuspended { return NO; }
- (BOOL)isVirtualDevice { return NO; }
- (NSArray<AVCaptureDevice *> *)constituentDevices { return @[]; }
- (NSArray<AVCaptureDeviceFormat *> *)formats { return @[_format]; }
- (AVCaptureDeviceFormat *)activeFormat { return _format; }
- (void)setActiveFormat:(AVCaptureDeviceFormat *)format {}
- (BOOL)lockForConfiguration:(NSError **)error { return YES; }
- (void)unlockForConfiguration {}
- (NSString *)description { return [NSString stringWithFormat:@"<ATMicrophone %p: %@ (attrapp's)>", self, self.localizedName]; }
@end

// The microphone where attrapp's audio library is in the process, which says so with AttrappAudioMicrophone; nil where
// it is not.
// The microphone's device types: AVCaptureDeviceTypeMicrophone since iOS 17, and the built-in one that apps written
// before it ask for.
static BOOL IsMicrophoneType(AVCaptureDeviceType type) {
#pragma clang diagnostic push
#pragma clang diagnostic ignored "-Wdeprecated-declarations"
    return [type isEqualToString:AVCaptureDeviceTypeMicrophone] || [type isEqualToString:AVCaptureDeviceTypeBuiltInMicrophone];
#pragma clang diagnostic pop
}

static ATMicrophone *TheMicrophone(void) {
    static ATMicrophone *microphone;
    static dispatch_once_t once;
    dispatch_once(&once, ^{
        if (dlsym(RTLD_DEFAULT, "AttrappAudioMicrophone")) microphone = [ATMicrophone make];
    });
    return microphone;
}

@interface ATMicrophoneInput : AVCaptureDeviceInput
@end

@implementation ATMicrophoneInput {
    NSArray<AVCaptureInputPort *> *_ports;
}

+ (instancetype)make {
    ATMicrophoneInput *input = [self alloc];
    GiveInternals(input);
    return input;
}

- (AVCaptureDevice *)device { return TheMicrophone(); }

// The microphone's ports: the whole microphone's, which `ports` has, and, as a phone's for a multi-camera session, one
// toward the back and one toward the front, which an app asks for by position (AVFoundation's multi-camera sample
// records each camera's side so). All three hear the same, the one microphone of attrapp's audio library.
- (NSArray<AVCaptureInputPort *> *)multiCamPorts {
    @synchronized (self) {
        if (!_ports) {
            NSMutableArray<AVCaptureInputPort *> *ports = [NSMutableArray array];
            for (NSNumber *position in @[@(AVCaptureDevicePositionUnspecified), @(AVCaptureDevicePositionBack), @(AVCaptureDevicePositionFront)]) {
                AVCaptureInputPort *port = MakePort(self, AVMediaTypeAudio, HeardDescription(), self.device.deviceType, position.integerValue);
                if (port) [ports addObject:port];
            }
            _ports = ports.count == 3 ? ports : @[];
        }
        return _ports;
    }
}

- (NSArray<AVCaptureInputPort *> *)ports {
    NSArray<AVCaptureInputPort *> *all = self.multiCamPorts;
    return all.count ? @[all.firstObject] : @[];
}

- (NSArray<AVCaptureInputPort *> *)portsWithMediaType:(AVMediaType)type sourceDeviceType:(AVCaptureDeviceType)deviceType
                                 sourceDevicePosition:(AVCaptureDevicePosition)position {
    return PortsMatching(self.multiCamPorts, type, deviceType, position);
}
- (NSString *)description { return [NSString stringWithFormat:@"<ATMicrophoneInput %p: iPhone Microphone (attrapp's)>", self]; }
@end

// How loud the microphone's last buffer was, in dB below full scale, as an audio connection's channel tells it.
static _Atomic float HeardAverage = -160, HeardPeak = -160;

@interface ATAudioChannel : AVCaptureAudioChannel
@end

@implementation ATAudioChannel
- (float)averagePowerLevel { return HeardAverage; }
- (float)peakHoldLevel { return HeardPeak; }
- (BOOL)isEnabled { return YES; }
@end

@interface ATCameraConnection : AVCaptureConnection
@end

static NSArray<AVCaptureInputPort *> *ImplicitPortsOf(AVCaptureOutput *output, AVCaptureVideoPreviewLayer *layer, BOOL sound);

// The angle an output's connection starts at, as AVFoundation's own -[AVCaptureConnection setupInternalStorage] sets
// it on a phone: 90 degrees, upright, for the outputs whose photos and movies carry their turn (photo, movie file and
// still image outputs), and 0 for the others, whose buffers would be turned physically. Its
// FigCapturePlatformMountsCamerasInLandscapeOrientation says yes for a phone's back camera and for a front camera whose
// own turn is 180 degrees, which FigCaptureCameraRequires180DegreesRotation then keeps at 90 too; the front camera of
// an iPad that has it on its long side starts otherwise. An app that never turns its photo connection is given an
// upright photo, as on a phone.
static CGFloat StartingAngle(AVCaptureOutput *output) {
    static Class still;
    static dispatch_once_t once;
    dispatch_once(&once, ^{ still = NSClassFromString(@"AVCaptureStillImageOutput"); });
    return [output isKindOfClass:AVCapturePhotoOutput.class] || [output isKindOfClass:AVCaptureMovieFileOutput.class]
        || (still && [output isKindOfClass:still]) ? 90 : 0;
}

@implementation ATCameraConnection {
    __weak AVCaptureOutput *_output;
    __weak AVCaptureVideoPreviewLayer *_layer;
    CGFloat _angle;
    BOOL _mirrored, _automaticMirroring, _enabled, _sound;
    AVCaptureVideoStabilizationMode _stabilization;
    NSArray<AVCaptureAudioChannel *> *_channels;
    NSArray<AVCaptureInputPort *> *_ports;           // those the app made it from; nil for one the library made
}

// A connection that the app made itself from ports of attrapp's inputs, as apps do in a multi-camera session: to an
// output, as the library makes them, or to a preview layer, which shows the camera upright, mirrored for the front one.
+ (instancetype)fromPorts:(NSArray<AVCaptureInputPort *> *)ports output:(AVCaptureOutput *)output layer:(AVCaptureVideoPreviewLayer *)layer {
    AVCaptureInputPort *port = ports.firstObject;
    ATCameraConnection *connection = [port.mediaType isEqual:AVMediaTypeAudio] ? [self forSoundOfOutput:output]
        : [self forOutput:output layer:layer angle:layer ? 90 : StartingAngle(output) mirrored:layer && port.sourceDevicePosition == AVCaptureDevicePositionFront];
    connection->_ports = [ports copy];
    return connection;
}

+ (instancetype)forSoundOfOutput:(AVCaptureOutput *)output {
    ATCameraConnection *connection = [self forOutput:output layer:nil angle:0 mirrored:NO];
    connection->_sound = YES;
    ATAudioChannel *channel = [ATAudioChannel alloc];
    GiveInternals(channel);
    connection->_channels = @[channel];
    return connection;
}

- (BOOL)carriesSound { return _sound; }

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

- (NSArray<AVCaptureInputPort *> *)inputPorts { return _ports ?: ImplicitPortsOf(_output, _layer, _sound); }
- (AVCaptureOutput *)output { return _output; }
- (AVCaptureVideoPreviewLayer *)videoPreviewLayer { return _layer; }
- (BOOL)isEnabled { return _enabled; }
- (void)setEnabled:(BOOL)enabled { _enabled = enabled; }
- (BOOL)isActive { return YES; }
- (NSArray<AVCaptureAudioChannel *> *)audioChannels { return _channels ?: @[]; }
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
- (NSString *)description {
    if (_sound) return [NSString stringWithFormat:@"<ATCameraConnection %p: sound (attrapp's)>", self];
    return [NSString stringWithFormat:@"<ATCameraConnection %p: %.0f°%@ (attrapp's)>", self, _angle, _mirrored ? @", mirrored" : @""];
}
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
- (void)expect:(NSUInteger)count;
@end

@implementation ATResolvedPhotoSettings {
    int64_t _identifier;
    CMVideoDimensions _dimensions, _preview, _live;
    BOOL _flash;
    NSUInteger _count;                               // the photos the delegate is given: a bracket's, or one
}

+ (instancetype)for:(AVCapturePhotoSettings *)settings dimensions:(CMVideoDimensions)dimensions preview:(CMVideoDimensions)preview flash:(BOOL)flash {
    return [self for:settings dimensions:dimensions preview:preview flash:flash live:(CMVideoDimensions){0, 0}];
}

// LIVE: the dimensions of a Live Photo's movie, where the photo has one.
+ (instancetype)for:(AVCapturePhotoSettings *)settings dimensions:(CMVideoDimensions)dimensions preview:(CMVideoDimensions)preview flash:(BOOL)flash
               live:(CMVideoDimensions)live {
    ATResolvedPhotoSettings *resolved = [self alloc];
    GiveInternals(resolved);
    resolved->_identifier = settings.uniqueID;
    resolved->_dimensions = dimensions;
    resolved->_preview = preview;
    resolved->_flash = flash;
    resolved->_live = live;
    resolved->_count = 1;
    return resolved;
}

- (void)expect:(NSUInteger)count { _count = count; }

- (int64_t)uniqueID { return _identifier; }
- (CMVideoDimensions)photoDimensions { return _dimensions; }
- (CMVideoDimensions)rawPhotoDimensions { return (CMVideoDimensions){0, 0}; }
- (CMVideoDimensions)previewDimensions { return _preview; }
- (CMVideoDimensions)embeddedThumbnailDimensions { return (CMVideoDimensions){0, 0}; }
- (CMVideoDimensions)rawEmbeddedThumbnailDimensions { return (CMVideoDimensions){0, 0}; }
- (CMVideoDimensions)portraitEffectsMatteDimensions { return (CMVideoDimensions){0, 0}; }
- (CMVideoDimensions)livePhotoMovieDimensions { return _live; }
- (BOOL)livePhotoMovieEnabled { return _live.width > 0; }
- (BOOL)isFlashEnabled { return _flash; }
- (BOOL)isRedEyeReductionEnabled { return NO; }
- (BOOL)isStillImageStabilizationEnabled { return NO; }
- (BOOL)isVirtualDeviceFusionEnabled { return NO; }
- (BOOL)isDualCameraFusionEnabled { return NO; }
- (NSUInteger)expectedPhotoCount { return _count; }
- (CMTimeRange)photoProcessingTimeRange { return CMTimeRangeMake(kCMTimeZero, CMTimeMake(50, 1000)); }
- (BOOL)isContentAwareDistortionCorrectionEnabled { return NO; }
- (BOOL)isFastCapturePrioritizationEnabled { return NO; }
@end

@interface ATCapturePhoto : AVCapturePhoto
- (void)setPixels:(CVPixelBufferRef)pixels count:(NSInteger)count sequence:(NSInteger)sequence bracket:(AVCaptureBracketedStillImageSettings *)bracket;
@end

@implementation ATCapturePhoto {
    id _image;                                       // a CGImage, as the sensor holds it
    NSDictionary *_metadata;                         // its orientation, which turns it as the connection says, Exif and TIFF
    id _preview;                                     // a CVPixelBuffer, when the settings ask for a preview
    id _previewImage;                                // a CGImage of it, made when asked for
    NSData *_data;
    ATResolvedPhotoSettings *_settings;
    CMTime _timestamp;
    id _pixels;                                      // a CVPixelBuffer, for an uncompressed format
    NSInteger _count, _sequence;                     // its place among the photos given, and in a bracket (0: none)
    AVCaptureBracketedStillImageSettings *_bracket;
}

+ (instancetype)of:(CGImageRef)image metadata:(NSDictionary *)metadata data:(NSData *)data preview:(CVPixelBufferRef)preview
          settings:(ATResolvedPhotoSettings *)settings {
    ATCapturePhoto *photo = [self alloc];
    GiveInternals(photo);
    photo->_image = (__bridge id)image;
    photo->_metadata = metadata;
    photo->_preview = (__bridge id)preview;
    photo->_data = data;
    photo->_settings = settings;
    photo->_timestamp = CMClockGetTime(CMClockGetHostTimeClock());
    photo->_count = 1;
    return photo;
}

- (void)setPixels:(CVPixelBufferRef)pixels count:(NSInteger)count sequence:(NSInteger)sequence bracket:(AVCaptureBracketedStillImageSettings *)bracket {
    _pixels = (__bridge id)pixels;
    _count = count;
    _sequence = sequence;
    _bracket = bracket;
}

- (CMTime)timestamp { return _timestamp; }
- (BOOL)isRawPhoto { return NO; }
- (CVPixelBufferRef)pixelBuffer { return (__bridge CVPixelBufferRef)_pixels; }
- (CVPixelBufferRef)previewPixelBuffer { return (__bridge CVPixelBufferRef)_preview; }
- (NSDictionary *)embeddedThumbnailPhotoFormat { return nil; }
- (AVDepthData *)depthData { return nil; }
- (AVPortraitEffectsMatte *)portraitEffectsMatte { return nil; }
- (AVSemanticSegmentationMatte *)semanticSegmentationMatteForType:(AVSemanticSegmentationMatteType)type { return nil; }
- (AVCameraCalibrationData *)cameraCalibrationData { return nil; }
- (AVCaptureResolvedPhotoSettings *)resolvedSettings { return _settings; }
- (NSInteger)photoCount { return _count; }
- (AVCaptureDeviceType)sourceDeviceType { return AVCaptureDeviceTypeBuiltInWideAngleCamera; }
- (AVCaptureBracketedStillImageSettings *)bracketSettings { return _bracket; }
// "the current result's count in the sequence, starting with 1 for the first result, or 0 if this photo is not part of
// a bracketed capture"
- (NSInteger)sequenceCount { return _sequence; }
- (AVCaptureLensStabilizationStatus)lensStabilizationStatus { return AVCaptureLensStabilizationStatusUnsupported; }
- (NSData *)fileDataRepresentation { return _data; }
- (NSData *)fileDataRepresentationWithCustomizer:(id<AVCapturePhotoFileDataRepresentationCustomizer>)customizer { return _data; }
- (CGImageRef)CGImageRepresentation { return (__bridge CGImageRef)_image; }
- (CGImageRef)previewCGImageRepresentation {
    @synchronized (self) {
        CGImageRef image = NULL;
        if (_preview && !_previewImage && VTCreateCGImageFromCVPixelBuffer((__bridge CVPixelBufferRef)_preview, NULL, &image) == noErr)
            _previewImage = CFBridgingRelease(image);
        return (__bridge CGImageRef)_previewImage;
    }
}
- (BOOL)isConstantColorFallbackPhoto { return NO; }

- (NSDictionary<NSString *, id> *)metadata { return _metadata ?: @{}; }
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
@property (nonatomic, strong) ATMicrophoneInput *microphone;           // the microphone in it, if any
@property (atomic) AudioQueueRef hearing;                              // the microphone's queue while the session runs
@property (nonatomic, copy) NSString *preset;
@property (atomic) BOOL running, warned, errorSaid;
@property (atomic) int link;                                           // the host's socket while there is one, else -1
@property (atomic) NSUInteger frames;
@property (atomic) NSInteger faces;                                    // how many faces its pictures had when last said
@property (atomic, copy) NSString *bodies;                             // and how many bodies of each kind
@property (atomic, strong) id latest;                                  // the latest picture, a CGImage, upright
@property (atomic) CMTime latestTime;                                  // when it came, on the host's clock
// While a photo output takes Live Photos: the last pictures (each its time, the host's JPEG and the zoom) and the
// microphone's last sound, and the movies still gathering theirs. livePhotoMovies is the lock for the three.
@property (nonatomic, strong) NSMutableArray *livePictures, *liveSounds, *livePhotoMovies;
@property (nonatomic, strong) NSHashTable<AVCaptureVideoPreviewLayer *> *layers;
@property (nonatomic, strong) NSMutableArray<AVCaptureOutput *> *outputs;   // those AVFoundation's session would not take
@property (nonatomic, strong) NSMutableSet<NSValue *> *busy;          // outputs whose delegate has a frame still
@property (nonatomic, strong) dispatch_queue_t queue;
// A multi-camera session has a share for each camera in it, which has its own link to the host and its own pictures for
// the outputs and preview layers connected to that camera; the session's own state keeps the microphone.
@property (nonatomic, strong) NSMutableArray<ATSession *> *shares;   // a multi-camera session's
@property (nonatomic, weak) ATSession *whole;                         // a share's: its session's
@end

@implementation ATSession
@end

static char StateKey, OutputKey, LayerKey, ConnectionKey, PictureKey, TypesKey, SettingsKey, TransferKey, DiscoveryKey, MaxPhotoKey, StabilityKey,
    RecordingKey, MovieSettingsKey, SoundSettingsKey, ExplicitKey, LiveKey;

static ATSession *NewState(AVCaptureSession *session) {
    ATSession *state = [ATSession new];
    state.session = session;
    state.link = -1;
    state.layers = [NSHashTable weakObjectsHashTable];
    state.outputs = [NSMutableArray array];
    state.busy = [NSMutableSet set];
    state.shares = [NSMutableArray array];
    state.livePictures = [NSMutableArray array];
    state.liveSounds = [NSMutableArray array];
    state.livePhotoMovies = [NSMutableArray array];
    state.queue = dispatch_queue_create("attrapp-camera.session", DISPATCH_QUEUE_SERIAL);
    return state;
}

static ATSession *StateOf(AVCaptureSession *session) {
    if (!session) return nil;
    @synchronized (session) {
        ATSession *state = objc_getAssociatedObject(session, &StateKey);
        if (!state) {
            state = NewState(session);
            objc_setAssociatedObject(session, &StateKey, state, OBJC_ASSOCIATION_RETAIN);
        }
        return state;
    }
}

static BOOL IsMultiCam(AVCaptureSession *session) {
    return [session isKindOfClass:AVCaptureMultiCamSession.class];
}

static NSArray<ATSession *> *SharesOf(ATSession *state) {
    @synchronized (state.shares) { return [state.shares copy] ?: @[]; }
}

static ATSession *ShareOfInput(ATSession *state, AVCaptureInput *input) {
    for (ATSession *share in SharesOf(state))
        if (share.input == input) return share;
    return nil;
}

// Whether a session has any of attrapp's devices in it: a camera, the microphone, or cameras in a multi-camera session.
static BOOL HasLibraryDevices(ATSession *state) {
    return state.input || state.microphone || SharesOf(state).count;
}

// The microphone of a session, and of a camera's share the microphone of its multi-camera session.
static ATMicrophoneInput *MicrophoneOf(ATSession *state) {
    return state.microphone ?: state.whole.microphone;
}

// An output or a preview layer added with no connections, or one whose connection the app took away, has only those
// that the app adds to the session itself.
static BOOL Explicit(id object) {
    return [objc_getAssociatedObject(object, &ExplicitKey) boolValue];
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

// The same when the session has the library's camera or its microphone.
static ATSession *LibrarySessionOfOutput(AVCaptureOutput *output) {
    ATSession *state = Recall(output, &OutputKey);
    return state.input || state.microphone ? state : nil;
}

static ATSession *CameraSessionOfLayer(AVCaptureVideoPreviewLayer *layer) {
    ATSession *state = Recall(layer, &LayerKey);
    return state.input ? state : nil;
}

static ATCameraDevice *CameraOf(ATSession *state) {
    return (ATCameraDevice *)state.input.device;
}

// The sensor's size: the session preset's, and for a camera of a multi-camera session, whose preset is always the
// input's priority, its active format's.
static CMVideoDimensions SensorSizeOf(ATSession *state) {
    if (state.whole) return CMVideoFormatDescriptionGetDimensions(CameraOf(state).activeFormat.formatDescription);
    return SensorSize(state.preset ?: AVCaptureSessionPresetHigh);
}

// An output's connection to the camera: the one the app added, or, for an output added with its connections, the one
// the library makes for it. None for an output with only the connections the app adds, until it adds one.
static ATCameraConnection *ConnectionOfOutput(AVCaptureOutput *output, ATSession *state) {
    ATCameraConnection *connection = objc_getAssociatedObject(output, &ConnectionKey);
    if (!connection && !Explicit(output)) {
        connection = [ATCameraConnection forOutput:output layer:nil angle:StartingAngle(output) mirrored:NO];
        objc_setAssociatedObject(output, &ConnectionKey, connection, OBJC_ASSOCIATION_RETAIN);
    }
    return connection;
}

static char SoundConnectionKey;

static ATCameraConnection *SoundConnectionOfOutput(AVCaptureOutput *output) {
    ATCameraConnection *connection = objc_getAssociatedObject(output, &SoundConnectionKey);
    if (!connection && !Explicit(output)) {
        connection = [ATCameraConnection forSoundOfOutput:output];
        objc_setAssociatedObject(output, &SoundConnectionKey, connection, OBJC_ASSOCIATION_RETAIN);
    }
    return connection;
}

// The outputs that take the microphone's sound: an audio data output, and a movie file output for its movie's sound.
static BOOL TakesSound(AVCaptureOutput *output) {
    return [output isKindOfClass:AVCaptureAudioDataOutput.class] || [output isKindOfClass:AVCaptureMovieFileOutput.class];
}

// An output's connection to the microphone where it has one: the one the app added, or for an output added with its
// connections, the microphone's where its session has it and the output takes sound.
static ATCameraConnection *SoundConnectionIfAny(AVCaptureOutput *output, ATSession *state) {
    if (Explicit(output)) return objc_getAssociatedObject(output, &SoundConnectionKey);
    return MicrophoneOf(state) && TakesSound(output) ? SoundConnectionOfOutput(output) : nil;
}

static ATCameraConnection *ConnectionOfLayer(AVCaptureVideoPreviewLayer *layer, ATSession *state) {
    ATCameraConnection *connection = objc_getAssociatedObject(layer, &ConnectionKey);
    if (!connection && !Explicit(layer)) {
        connection = [ATCameraConnection forOutput:nil layer:layer angle:90 mirrored:CameraOf(state).position == AVCaptureDevicePositionFront];
        objc_setAssociatedObject(layer, &ConnectionKey, connection, OBJC_ASSOCIATION_RETAIN);
    }
    return connection;
}

// The ports of a connection that the library made: the camera's pictures, or the objects found in them for a metadata
// output, and the whole microphone's for sound.
static NSArray<AVCaptureInputPort *> *ImplicitPortsOf(AVCaptureOutput *output, AVCaptureVideoPreviewLayer *layer, BOOL sound) {
    ATSession *state = layer ? Recall(layer, &LayerKey) : Recall(output, &OutputKey);
    if (sound) return [MicrophoneOf(state) portsWithMediaType:AVMediaTypeAudio sourceDeviceType:nil sourceDevicePosition:AVCaptureDevicePositionUnspecified] ?: @[];
    AVMediaType type = [output isKindOfClass:AVCaptureMetadataOutput.class] ? AVMediaTypeMetadataObject : AVMediaTypeVideo;
    return [state.input portsWithMediaType:type sourceDeviceType:nil sourceDevicePosition:AVCaptureDevicePositionUnspecified] ?: @[];
}

#pragma mark - Geometry

// A point of the upright picture, normalized with the origin top left, in the sensor's space. Either camera's sensor
// lies as the picture turned a quarter to the left (an orientation of `.right` reads it), the front camera's picture
// being what it sees, not mirrored, as a photo has it. AVFoundation's preview layer turns either camera's sensor alike
// for a phone held upright and mirrors the front one's apart from that (-[AVCaptureVideoPreviewLayer
// _updatePreviewTransforms], camera-views-152), and its face objects' angles come out as a mirroring layer shows them
// only so (camera-views-148).
// Apple's samples read the front camera's buffers with `.leftMirrored`, which gives them as its mirrored preview shows.
static CGPoint SensorPointOf(CGPoint upright) {
    return CGPointMake(upright.y, 1 - upright.x);
}

static CGPoint UprightPointOf(CGPoint sensor) {
    return CGPointMake(1 - sensor.y, sensor.x);
}

// An angle in degrees from 0 up to 360, as a face object's angles are.
static CGFloat Degrees(CGFloat angle) {
    angle = fmod(angle, 360);
    return angle < 0 ? angle + 360 : angle;
}

// A face's roll, clockwise as seen, from the upright picture to the sensor's space and back: the sensor turns it a
// quarter to the left, so that an upright face lies at 270.
static CGFloat SensorRollOf(CGFloat upright) {
    return Degrees(upright + 270);
}

static CGFloat UprightRollOf(CGFloat sensor) {
    return Degrees(sensor - 270);
}

// A face as AVFoundation makes one, of its own class and by its own initializer, so that it describes, compares and
// copies itself as a phone's does and throws as one does where an angle it lacks is read. It is given its number as
// the dictionary that a phone's camera describes a face with gives it, `FaceID`, which AVFoundation makes its objectID
// as well (-[AVMetadataObject initWithType:…optionalInfoDict:…], read on the Mac, camera-bodies-1); its groupID stays
// -1, "not available". Nil where the initializer is not there.
static AVMetadataFaceObject *FaceObject(NSInteger faceID, BOOL hasRoll, CGFloat roll, BOOL hasYaw, CGFloat yaw, CMTime time, CMTime duration,
                                        CGRect bounds) {
    SEL initializer = NSSelectorFromString(@"initWithFaceID:hasRollAngle:rollAngle:hasYawAngle:yawAngle:hasPitchAngle:pitchAngle:time:duration:"
                                           @"bounds:optionalInfoDict:originalMetadataObject:sourceCaptureInput:");
    if ([AVMetadataFaceObject instancesRespondToSelector:initializer])
        return ((AVMetadataFaceObject *(*)(id, SEL, NSInteger, BOOL, CGFloat, BOOL, CGFloat, BOOL, CGFloat, CMTime, CMTime, CGRect, id, id, id))objc_msgSend)(
            [AVMetadataFaceObject alloc], initializer, faceID, hasRoll, roll, hasYaw, yaw, NO, 0, time, duration, bounds, @{@"FaceID": @(faceID)}, nil, nil);
    initializer = NSSelectorFromString(@"initWithFaceID:hasRollAngle:rollAngle:hasYawAngle:yawAngle:hasPitchAngle:pitchAngle:time:duration:bounds:");
    if (![AVMetadataFaceObject instancesRespondToSelector:initializer]) return nil;
    return ((AVMetadataFaceObject *(*)(id, SEL, NSInteger, BOOL, CGFloat, BOOL, CGFloat, BOOL, CGFloat, CMTime, CMTime, CGRect))objc_msgSend)(
        [AVMetadataFaceObject alloc], initializer, faceID, hasRoll, roll, hasYaw, yaw, NO, 0, time, duration, bounds);
}

// A human body, a cat, a dog or a salient object as AVFoundation makes one, of its own class and by its own
// initializer. A body is given its number as a phone's camera gives it, `ID`, which AVFoundation makes its bodyID and
// its objectID; a salient object keeps it as its objectID. Nil where the class or its initializer is not there.
static AVMetadataObject *BodyObject(AVMetadataObjectType type, NSInteger number, CMTime time, CMTime duration, CGRect bounds) {
    Class kind = NSClassFromString(BodyClasses()[type]);
    if (!kind) return nil;
    BOOL body = [kind isSubclassOfClass:AVMetadataBodyObject.class];
    SEL initializer = NSSelectorFromString(body ? @"initWithBodyID:time:duration:bounds:optionalInfoDict:originalMetadataObject:sourceCaptureInput:"
                                                : @"initWithObjectID:time:duration:bounds:optionalInfoDict:originalMetadataObject:sourceCaptureInput:");
    if ([kind instancesRespondToSelector:initializer])
        return ((AVMetadataObject *(*)(id, SEL, NSInteger, CMTime, CMTime, CGRect, id, id, id))objc_msgSend)(
            [kind alloc], initializer, number, time, duration, bounds, @{@"ID": @(number)}, nil, nil);
    initializer = NSSelectorFromString(body ? @"initWithBodyID:time:duration:bounds:" : @"initWithObjectID:time:duration:bounds:");
    if (![kind instancesRespondToSelector:initializer]) return nil;
    return ((AVMetadataObject *(*)(id, SEL, NSInteger, CMTime, CMTime, CGRect))objc_msgSend)([kind alloc], initializer, number, time, duration, bounds);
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
    CGPoint upright = UprightPointOf(sensor);
    if (LayerMirrored(layer, state)) upright.x = 1 - upright.x;
    CGRect shown = PictureRectIn(layer, state);
    return CGPointMake(shown.origin.x + upright.x * shown.size.width, shown.origin.y + upright.y * shown.size.height);
}

static CGPoint SensorPointOfLayerPoint(CGPoint point, AVCaptureVideoPreviewLayer *layer, ATSession *state) {
    CGRect shown = PictureRectIn(layer, state);
    CGPoint upright = CGPointMake((point.x - shown.origin.x) / shown.size.width, (point.y - shown.origin.y) / shown.size.height);
    if (LayerMirrored(layer, state)) upright.x = 1 - upright.x;
    return SensorPointOf(upright);
}

static CGRect RectAround(CGPoint a, CGPoint b) {
    return CGRectMake(MIN(a.x, b.x), MIN(a.y, b.y), fabs(a.x - b.x), fabs(a.y - b.y));
}

// The transform from the upright picture's pixels to a buffer's, both with the origin top left: the sensor's way of
// lying, then the connection's rotation clockwise, then its mirroring.
static CGAffineTransform BufferTransform(size_t width, size_t height, CGFloat angle, BOOL mirrored, size_t *bufferWidth, size_t *bufferHeight) {
    // Upright (a, b) to the sensor's buffer (x, y), whose width is the picture's height.
    CGAffineTransform transform = CGAffineTransformMake(0, -1, 1, 0, 0, width);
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

// A session's outputs; a camera's share of a multi-camera session has those the app connected to that camera.
static NSArray<AVCaptureOutput *> *OutputsOf(ATSession *state) {
    NSMutableArray<AVCaptureOutput *> *outputs = [NSMutableArray array];
    AVCaptureSession *session = state.session;
    if (session) [outputs addObjectsFromArray:session.outputs];      // the replaced getter: AVFoundation's and the library's
    if (state.whole)
        [outputs filterUsingPredicate:[NSPredicate predicateWithBlock:^BOOL(AVCaptureOutput *output, NSDictionary *bindings) {
                     return Recall(output, &OutputKey) == state;
                 }]];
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
            if (!ConnectionOfLayer(layer, state)) continue;              // one with no connection shows nothing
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

// The BGRA buffer in the pixel format wanted, by VideoToolbox; the buffer itself when it is BGRA that is wanted.
static CVPixelBufferRef InFormat(CVPixelBufferRef bgra, OSType wanted, VTPixelTransferSessionRef transfer) {
    if (wanted == kCVPixelFormatType_32BGRA) return bgra;
    CVPixelBufferRef converted = NULL;
    if (transfer && CVPixelBufferCreate(NULL, CVPixelBufferGetWidth(bgra), CVPixelBufferGetHeight(bgra), wanted,
                                        (__bridge CFDictionaryRef)@{(id)kCVPixelBufferIOSurfacePropertiesKey: @{}}, &converted) == kCVReturnSuccess &&
        VTPixelTransferSessionTransferImage(transfer, bgra, converted) != noErr) {
        CVPixelBufferRelease(converted);
        converted = NULL;
    }
    CVPixelBufferRelease(bgra);
    return converted;
}

// A BGRA buffer of the upright picture as a camera's buffer holds it, turned ANGLE clockwise and mirrored or not as a
// connection says; WANTEDWIDTH x WANTEDHEIGHT where those are given, the turned picture's size where not.
static CVPixelBufferRef TurnedPixels(CGImageRef upright, CGFloat angle, BOOL mirrored, size_t wantedWidth, size_t wantedHeight) {
    size_t width = 0, height = 0;
    CGAffineTransform transform = BufferTransform(CGImageGetWidth(upright), CGImageGetHeight(upright), angle, mirrored, &width, &height);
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
    return bgra;
}

// A pixel buffer of the output's format from the upright picture, turned as its connection says.
static CVPixelBufferRef PixelsFor(CGImageRef upright, AVCaptureVideoDataOutput *output, ATSession *state) {
    ATCameraConnection *connection = ConnectionOfOutput(output, state);
    NSDictionary *settings = objc_getAssociatedObject(output, &SettingsKey);
    CVPixelBufferRef bgra = TurnedPixels(upright, connection.videoRotationAngle, connection.isVideoMirrored,
                                         [settings[(id)kCVPixelBufferWidthKey] unsignedLongValue], [settings[(id)kCVPixelBufferHeightKey] unsignedLongValue]);
    if (!bgra) return NULL;
    OSType wanted = [settings[(id)kCVPixelBufferPixelFormatTypeKey] unsignedIntValue] ?: kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange;
    if (wanted == kCVPixelFormatType_32BGRA) return bgra;
    VTPixelTransferSessionRef transfer = (__bridge VTPixelTransferSessionRef)objc_getAssociatedObject(output, &TransferKey);
    if (!transfer && VTPixelTransferSessionCreate(NULL, &transfer) == noErr) {
        objc_setAssociatedObject(output, &TransferKey, (__bridge id)transfer, OBJC_ASSOCIATION_RETAIN);
        CFRelease(transfer);
    }
    return InFormat(bgra, wanted, transfer);
}

// The preview AVFoundation delivers with a photo whose settings ask for one: the photo made smaller, its aspect kept,
// to fit the width and height the settings give, in the pixel format they give. The box is given as the camera sees,
// landscape, like a phone's photo before its orientation is applied, as the photo lies; a box the other way round is
// turned to match.
static CVPixelBufferRef PreviewOf(CGImageRef image, NSDictionary *format) {
    size_t width = CGImageGetWidth(image), height = CGImageGetHeight(image);
    double boxWidth = [format[(id)kCVPixelBufferWidthKey] doubleValue], boxHeight = [format[(id)kCVPixelBufferHeightKey] doubleValue];
    if ((boxWidth > boxHeight) != (width > height)) {
        double turned = boxWidth;
        boxWidth = boxHeight, boxHeight = turned;
    }
    if (boxWidth > 0 && boxHeight > 0) {
        double scale = MIN(1, MIN(boxWidth / width, boxHeight / height));
        width = MAX(1, (size_t)lround(width * scale)), height = MAX(1, (size_t)lround(height * scale));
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
        CGContextSetInterpolationQuality(context, kCGInterpolationHigh);
        CGContextDrawImage(context, CGRectMake(0, 0, width, height), image);
        CGContextRelease(context);
    }
    CVPixelBufferUnlockBaseAddress(bgra, 0);
    static VTPixelTransferSessionRef transfer;       // made once, used on the photos' queue alone
    OSType wanted = [format[(id)kCVPixelBufferPixelFormatTypeKey] unsignedIntValue] ?: kCVPixelFormatType_32BGRA;
    if (!transfer && wanted != kCVPixelFormatType_32BGRA) VTPixelTransferSessionCreate(NULL, &transfer);
    return InFormat(bgra, wanted, transfer);
}

// What a phone's camera tells of each frame goes with it as attachments that propagate: among them the exposure it was
// taken with, in an Exif dictionary. The library's frames carry the exposure its camera answers with (VisionKit's
// scanner works out the scene's luminosity from it, and copies the attachments without looking).
static NSDictionary *ExifOf(ATCameraDevice *camera) {
    double aperture = camera.lensAperture, seconds = CMTimeGetSeconds(camera.exposureDuration), iso = camera.ISO;
    double av = 2 * log2(aperture), tv = -log2(seconds), sv = log2(iso / 3.125);
    return @{(id)kCGImagePropertyExifFNumber: @(aperture), (id)kCGImagePropertyExifExposureTime: @(seconds),
             (id)kCGImagePropertyExifISOSpeedRatings: @[@(iso)], (id)kCGImagePropertyExifApertureValue: @(av),
             (id)kCGImagePropertyExifShutterSpeedValue: @(tv), (id)kCGImagePropertyExifBrightnessValue: @(av + tv - sv),
             (id)kCGImagePropertyExifExposureBiasValue: @(camera.exposureTargetBias)};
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
    CMSetAttachment(sample, kCGImagePropertyExifDictionary, (__bridge CFDictionaryRef)ExifOf(CameraOf(state)), kCMAttachmentMode_ShouldPropagate);
    if ([objc_getAssociatedObject(output, &StabilityKey) boolValue])
        CMSetAttachment(sample, CFSTR("SceneStabilityMetric"), (__bridge CFNumberRef)@1.0, kCMAttachmentMode_ShouldPropagate);
    ATCameraConnection *connection = ConnectionOfOutput(output, state);
    dispatch_async(queue, ^{
        [delegate captureOutput:output didOutputSampleBuffer:sample fromConnection:connection];
        CFRelease(sample);
        @synchronized (state.busy) { [state.busy removeObject:key]; }
    });
}

// The codes, faces and bodies that the host found in a picture, to a metadata output's delegate as the kinds it asks
// for, in the sensor's space. FACES and BODIES are nil where the host did not look for them.
static void FeedMetadata(ATSession *state, AVCaptureMetadataOutput *output, NSArray<NSDictionary *> *codes, NSArray<NSDictionary *> *faces,
                         NSArray<NSDictionary *> *bodies, CMTime time, CMTime duration) {
    id<AVCaptureMetadataOutputObjectsDelegate> delegate = output.metadataObjectsDelegate;
    dispatch_queue_t queue = output.metadataObjectsCallbackQueue;
    NSArray<AVMetadataObjectType> *types = TypesOf(output);
    if (!delegate || !queue || !types.count || ![delegate respondsToSelector:@selector(captureOutput:didOutputMetadataObjects:fromConnection:)]) return;
    CGRect interest = output.rectOfInterest;
    NSMutableArray<AVMetadataObject *> *objects = [NSMutableArray array];
    for (NSDictionary *code in codes) {
        if (![types containsObject:code[@"type"]] || ![code[@"string"] isKindOfClass:NSString.class]) continue;
        NSMutableArray<NSValue *> *corners = [NSMutableArray array];
        for (NSArray<NSNumber *> *corner in code[@"corners"])
            if (corner.count == 2) [corners addObject:[NSValue valueWithCGPoint:SensorPointOf(CGPointMake(corner[0].doubleValue, corner[1].doubleValue))]];
        ATCodeObject *object = [ATCodeObject code:code[@"type"] string:code[@"string"] corners:corners time:time duration:duration];
        if (CGRectIsEmpty(interest) || CGRectIntersectsRect(object.bounds, interest)) [objects addObject:object];
    }
    // Where the app asks for faces it hears of them with every picture, and of none with an empty array, as from
    // AVFoundation on a phone, which hands a delegate a collection for each frame its camera reported faces on, empty
    // ones too (camera-views-144), so that an app can take down what it showed for a face that has gone.
    BOOL facesLooked = faces && [types containsObject:AVMetadataObjectTypeFace];
    NSInteger found = 0;
    for (NSDictionary *face in facesLooked ? faces : @[]) {
        NSArray<NSNumber *> *box = [face[@"box"] isKindOfClass:NSArray.class] ? face[@"box"] : nil;
        if (box.count != 4) continue;
        CGPoint corner = SensorPointOf(CGPointMake(box[0].doubleValue, box[1].doubleValue));
        CGPoint opposite = SensorPointOf(CGPointMake(box[0].doubleValue + box[2].doubleValue, box[1].doubleValue + box[3].doubleValue));
        NSNumber *roll = [face[@"roll"] isKindOfClass:NSNumber.class] ? face[@"roll"] : nil;
        NSNumber *yaw = [face[@"yaw"] isKindOfClass:NSNumber.class] ? face[@"yaw"] : nil;
        AVMetadataFaceObject *object = FaceObject([face[@"id"] integerValue], roll != nil, SensorRollOf(roll.doubleValue), yaw != nil,
                                                  Degrees(yaw.doubleValue), time, duration, RectAround(corner, opposite));
        if (!object) continue;
        found += 1;
        if (CGRectIsEmpty(interest) || CGRectIntersectsRect(object.bounds, interest)) [objects addObject:object];
    }
    if (facesLooked && found != state.faces) {
        Say(@"%ld %@ in the camera's pictures", (long)found, found == 1 ? @"face" : @"faces");
        state.faces = found;
    }
    // Bodies, cats, dogs and salient objects likewise: AVFoundation notes each kind that its camera reported on in a
    // frame, whether or not it found one (-[AVCaptureMetadataOutput _processSampleBuffer:], camera-views-144).
    NSMutableArray<AVMetadataObjectType> *kinds = [NSMutableArray array];
    for (AVMetadataObjectType type in bodies ? BodyClasses().allKeys : @[]) if ([types containsObject:type]) [kinds addObject:type];
    NSCountedSet<AVMetadataObjectType> *counted = [NSCountedSet set];
    for (NSDictionary *body in kinds.count ? bodies : @[]) {
        NSArray<NSNumber *> *box = [body[@"box"] isKindOfClass:NSArray.class] ? body[@"box"] : nil;
        if (![body[@"type"] isKindOfClass:NSString.class] || ![kinds containsObject:body[@"type"]] || box.count != 4) continue;
        CGPoint corner = SensorPointOf(CGPointMake(box[0].doubleValue, box[1].doubleValue));
        CGPoint opposite = SensorPointOf(CGPointMake(box[0].doubleValue + box[2].doubleValue, box[1].doubleValue + box[3].doubleValue));
        AVMetadataObject *object = BodyObject(body[@"type"], [body[@"id"] integerValue], time, duration, RectAround(corner, opposite));
        if (!object) continue;
        [counted addObject:object.type];
        if (CGRectIsEmpty(interest) || CGRectIntersectsRect(object.bounds, interest)) [objects addObject:object];
    }
    NSMutableArray<NSString *> *counts = [NSMutableArray array];
    for (AVMetadataObjectType type in [kinds sortedArrayUsingSelector:@selector(compare:)])
        [counts addObject:[NSString stringWithFormat:@"%lu %@", (unsigned long)[counted countForObject:type], type]];
    NSString *said = [counts componentsJoinedByString:@", "];
    if (kinds.count && ![said isEqualToString:state.bodies]) {
        Say(@"in the camera's pictures: %@", said);
        state.bodies = said;
    }
    if (!objects.count && !facesLooked && !kinds.count) return;
    ATCameraConnection *connection = ConnectionOfOutput(output, state);
    dispatch_async(queue, ^{ [delegate captureOutput:output didOutputMetadataObjects:objects fromConnection:connection]; });
}

// A movie file output's recording with attrapp's camera: a QuickTime movie written by AVFoundation's own AVAssetWriter
// from the camera's pictures as they come. As a phone's movie output writes it, the track lies as the sensor does and
// carries the connection's rotation as its transform, so a recording held upright is 1920 x 1080 turned 90 degrees.
@interface ATRecording : NSObject
@property (nonatomic, strong) NSURL *url;
@property (nonatomic, strong) id<AVCaptureFileOutputRecordingDelegate> delegate;   // held until it is told the end
@property (nonatomic, copy) NSArray<AVCaptureConnection *> *connections;
@property (atomic, strong) AVAssetWriter *writer;                                 // set once it writes
@property (nonatomic, strong) AVAssetWriterInput *video, *sound;                  // sound where the session has the microphone
@property (nonatomic, strong) AVAssetWriterInputPixelBufferAdaptor *adaptor;
@property (nonatomic, strong) dispatch_queue_t queue;                              // the writer's work, in turn
@property (nonatomic) CMVideoDimensions size;
@property (nonatomic) BOOL mirrored;
@property (atomic) BOOL started, paused, stopping;
@property (atomic) BOOL finished;                                                 // its end begun on the queue: nothing more is written
@property (atomic) BOOL begun, ended, toldPaused;                                  // what the output says (SaysRecording)
@property (atomic) CMTime pausedAt, pausedFor, stoppedAt;                         // on the host's clock
@property (atomic) CMTime first, last, duration;                                   // on the file's: less the pauses
@property (atomic) NSInteger pending;                                              // pictures not yet written
@property (atomic, strong) NSError *reason;                                        // why it stopped, if not asked to
@end

@implementation ATRecording
@end

static void FinishRecording(AVCaptureMovieFileOutput *output, ATRecording *recording, NSError *reason, CMTime at);

// What the output says of its recording, as AVFoundation's movie output says it: `recording` from just before the
// delegate is told the start until just before it is told the end, and `paused` from just after it is told a pause
// until it is told the resumption or the end. stopRecording changes neither, so the URL is still the output's while
// the file is finished. CameraUI's engine relies on that: it asks the
// output for the URL right after stopping it, to find the request it recorded for.
static BOOL SaysRecording(ATRecording *recording) {
    return recording.begun && !recording.ended;
}

static BOOL SaysPaused(ATRecording *recording) {
    return recording.toldPaused && !recording.ended;
}

// CHANGE made to RECORDING, with observers of the output's `recording` and `paused` told where the answer changes, as
// AVFoundation tells them; none where a newer recording is what the output answers for.
static void ChangeRecording(AVCaptureMovieFileOutput *output, ATRecording *recording, BOOL recordingChanges, BOOL pausedChanges, void (^change)(void)) {
    BOOL current = objc_getAssociatedObject(output, &RecordingKey) == recording;
    if (current && recordingChanges) [output willChangeValueForKey:@"recording"];
    if (current && pausedChanges) [output willChangeValueForKey:@"paused"];
    change();
    if (current && pausedChanges) [output didChangeValueForKey:@"paused"];
    if (current && recordingChanges) [output didChangeValueForKey:@"recording"];
}

// A recording's error as AVFoundation gives it: whether the file was finished all the same, and the reason.
static NSError *RecordingError(NSInteger code, BOOL finished, NSString *reason) {
    return [NSError errorWithDomain:AVFoundationErrorDomain code:code
                           userInfo:@{AVErrorRecordingSuccessfullyFinishedKey: @(finished), NSLocalizedFailureReasonErrorKey: reason}];
}

static int64_t FileSizeOf(NSURL *url) {
    return [[NSFileManager.defaultManager attributesOfItemAtPath:url.path error:nil] fileSize];
}

// The file begun at AT, its first picture's time, or its first sound's where it has no pictures, and the delegate told.
static void BeginRecording(AVCaptureMovieFileOutput *output, ATRecording *recording, CMTime at) {
    [recording.writer startSessionAtSourceTime:at];
    recording.first = at;
    recording.started = YES;
    id<AVCaptureFileOutputRecordingDelegate> delegate = recording.delegate;
    SEL withStart = @selector(captureOutput:didStartRecordingToOutputFileAtURL:startPTS:fromConnections:);
    dispatch_async(dispatch_get_global_queue(QOS_CLASS_USER_INITIATED, 0), ^{
        ChangeRecording(output, recording, !recording.ended, NO, ^{ recording.begun = YES; });
        if ([delegate respondsToSelector:withStart])
            ((void (*)(id, SEL, id, id, CMTime, id))objc_msgSend)(delegate, withStart, output, recording.url, at, recording.connections);
        else if ([delegate respondsToSelector:@selector(captureOutput:didStartRecordingToOutputFileAtURL:fromConnections:)])
            [delegate captureOutput:output didStartRecordingToOutputFileAtURL:recording.url fromConnections:recording.connections];
    });
    if (recording.video)
        Say(@"recording a movie of %d x %d, turned %.0f°, %@, to %@", recording.size.width, recording.size.height,
            ConnectionOfOutput(output, CameraSessionOfOutput(output)).videoRotationAngle, recording.sound ? @"with sound" : @"without sound",
            recording.url.lastPathComponent);
    else
        Say(@"recording sound alone to %@", recording.url.lastPathComponent);
}

// A recording ends at its longest duration exactly: whether AT has reached it, and if so the recording finished there.
static BOOL ReachedLongest(AVCaptureMovieFileOutput *output, ATRecording *recording, CMTime at) {
    CMTime limit = output.maxRecordedDuration;
    if (!CMTIME_IS_NUMERIC(limit) || CMTimeCompare(CMTimeSubtract(at, recording.first), limit) < 0) return NO;
    FinishRecording(output, recording, RecordingError(AVErrorMaximumDurationReached, YES, @"the recording reached its longest duration"),
                    CMTimeAdd(CMTimeAdd(recording.first, limit), recording.pausedFor));
    return YES;
}

// And at its largest size, with what was written last that reached it.
static void CheckLargest(AVCaptureMovieFileOutput *output, ATRecording *recording) {
    if (output.maxRecordedFileSize > 0 && FileSizeOf(recording.url) >= output.maxRecordedFileSize)
        FinishRecording(output, recording, RecordingError(AVErrorMaximumFileSizeReached, YES, @"the recording reached its largest size"), kCMTimeInvalid);
}

static void WriteFrame(AVCaptureMovieFileOutput *output, ATRecording *recording, CGImageRef upright, CMTime time) {
    if (recording.finished) return;                                    // queued after the end, whose session may be cancelled
    CMTime at;
    @synchronized (recording) {
        if (recording.stopping && CMTimeCompare(time, recording.stoppedAt) >= 0) return;
        if (recording.paused && CMTimeCompare(time, recording.pausedAt) >= 0) return;
        at = CMTimeSubtract(time, recording.pausedFor);
    }
    if (!recording.started) BeginRecording(output, recording, at);
    if (ReachedLongest(output, recording, at)) return;
    if (!recording.video.readyForMoreMediaData) return;                // the encoder is behind; the picture is left out
    CVPixelBufferRef pixels = TurnedPixels(upright, 0, recording.mirrored, recording.size.width, recording.size.height);
    BOOL written = pixels && [recording.adaptor appendPixelBuffer:pixels withPresentationTime:at];
    CVPixelBufferRelease(pixels);
    if (!written) {
        FinishRecording(output, recording, recording.writer.error ?: RecordingError(AVErrorUnknown, NO, @"the movie's picture could not be written"), kCMTimeInvalid);
        return;
    }
    recording.last = at;
    CheckLargest(output, recording);
}

// A picture for a movie output that records: written on the recording's queue, and left out while two are waiting.
static void FeedMovie(AVCaptureMovieFileOutput *output, CGImageRef upright, CMTime time) {
    ATRecording *recording = objc_getAssociatedObject(output, &RecordingKey);
    if (!recording.writer || recording.stopping || recording.paused) return;
    @synchronized (recording) {
        if (recording.pending >= 2) return;
        recording.pending += 1;
    }
    id picture = (__bridge id)upright;
    dispatch_async(recording.queue, ^{
        WriteFrame(output, recording, (__bridge CGImageRef)picture, time);
        @synchronized (recording) { recording.pending -= 1; }
    });
}

// The end of a recording, asked for or not, AT on the host's clock (now where it is not given): no more pictures; the
// file finished on the recording's queue once those before have been written, and the delegate told, with REASON if
// it was not asked for.
static void FinishRecording(AVCaptureMovieFileOutput *output, ATRecording *recording, NSError *reason, CMTime at) {
    CMTime now = CMClockGetTime(CMClockGetHostTimeClock());
    @synchronized (recording) {
        if (recording.stopping) return;
        recording.stopping = YES;
        if (reason) recording.reason = reason;
        recording.stoppedAt = CMTIME_IS_VALID(at) ? at : recording.paused ? recording.pausedAt : now;
    }
    dispatch_async(recording.queue, ^{
        recording.finished = YES;
        AVAssetWriter *writer = recording.writer;
        void (^tell)(NSError *) = ^(NSError *error) {
            id<AVCaptureFileOutputRecordingDelegate> delegate = recording.delegate;
            recording.delegate = nil;
            ChangeRecording(output, recording, SaysRecording(recording), SaysPaused(recording), ^{ recording.ended = YES; });
            Say(@"the movie %@ ended after %.1f s, %lld bytes%@", recording.url.lastPathComponent, CMTimeGetSeconds(recording.duration),
                FileSizeOf(recording.url), error ? [NSString stringWithFormat:@": %@", error.localizedFailureReason ?: error.localizedDescription] : @"");
            [delegate captureOutput:output didFinishRecordingToOutputFileAtURL:recording.url fromConnections:recording.connections error:error];
        };
        if (!recording.started || writer.status != AVAssetWriterStatusWriting) {
            if (writer.status == AVAssetWriterStatusWriting) [writer cancelWriting];
            tell(recording.reason ?: writer.error ?: RecordingError(AVErrorNoDataCaptured, NO, recording.video ? @"no picture came before the recording ended"
                                                                                                              : @"no sound came before the recording ended"));
            return;
        }
        // At least to the end of what was written: a thirtieth of a second after the last picture, or the last sound.
        CMTime end = CMTimeSubtract(recording.stoppedAt, recording.pausedFor);
        if (CMTimeCompare(end, recording.last) <= 0) end = recording.video ? CMTimeAdd(recording.last, CMTimeMake(1, 30)) : recording.last;
        recording.duration = CMTimeSubtract(end, recording.first);
        [recording.video markAsFinished];
        [recording.sound markAsFinished];
        [writer endSessionAtSourceTime:end];
        [writer finishWritingWithCompletionHandler:^{
            tell(writer.status == AVAssetWriterStatusCompleted ? recording.reason : (writer.error ?: recording.reason));
        }];
    });
}

// The recordings of a session's movie outputs end with it.
static void FinishRecordings(ATSession *state) {
    for (AVCaptureOutput *output in OutputsOf(state)) {
        ATRecording *recording = [output isKindOfClass:AVCaptureMovieFileOutput.class] ? objc_getAssociatedObject(output, &RecordingKey) : nil;
        if (recording && !recording.stopping) FinishRecording((AVCaptureMovieFileOutput *)output, recording, nil, kCMTimeInvalid);
    }
}

// The microphone's sound for a recording, AAC as a phone's movie output records it from one microphone; also what an
// audio data output recommends to an app that writes its own movies.
static NSDictionary<NSString *, id> *SoundSettings(void) {
    return @{AVFormatIDKey: @(kAudioFormatMPEG4AAC), AVSampleRateKey: @48000, AVNumberOfChannelsKey: @1, AVEncoderBitRateKey: @96000};
}

// The sound's settings for a movie: those the app gave the microphone's connection (an empty dictionary keeps the sound
// as heard), else the AAC above.
static NSDictionary<NSString *, id> *SoundSettingsOf(AVCaptureMovieFileOutput *output) {
    return objc_getAssociatedObject(output, &SoundSettingsKey) ?: SoundSettings();
}

// The microphone's sound for a movie that records: written on the recording's queue, on the file's clock less the
// pauses. A movie with pictures begins with its first picture, and sound before it is left out; a movie of sound alone
// begins with its first sound, and ends at its limits as one with pictures does.
static void WriteSound(AVCaptureMovieFileOutput *output, ATRecording *recording, CMSampleBufferRef sample) {
    if (recording.finished) return;
    CMTime time = CMSampleBufferGetPresentationTimeStamp(sample), at;
    @synchronized (recording) {
        if (recording.stopping && CMTimeCompare(time, recording.stoppedAt) >= 0) return;
        if (recording.paused && CMTimeCompare(time, recording.pausedAt) >= 0) return;
        at = CMTimeSubtract(time, recording.pausedFor);
    }
    BOOL alone = recording.video == nil;
    if (!recording.started) {
        if (!alone) return;
        BeginRecording(output, recording, at);
    }
    if (alone && ReachedLongest(output, recording, at)) return;
    if (!recording.sound.readyForMoreMediaData) return;
    CMSampleBufferRef shifted = NULL;
    if (CMTimeCompare(time, at) != 0) {
        CMSampleTimingInfo timing = {CMTimeMake(1, 48000), at, kCMTimeInvalid};
        CMSampleBufferCreateCopyWithNewTiming(NULL, sample, 1, &timing, &shifted);
    } else {
        shifted = (CMSampleBufferRef)CFRetain(sample);
    }
    BOOL written = shifted && [recording.sound appendSampleBuffer:shifted];
    if (shifted) CFRelease(shifted);
    if (!written) {
        if (alone) FinishRecording(output, recording, recording.writer.error ?: RecordingError(AVErrorUnknown, NO, @"the movie's sound could not be written"),
                                   kCMTimeInvalid);
        else if (recording.writer.error) Say(@"the movie's sound could not be written: %@", recording.writer.error.localizedDescription);
        return;
    }
    if (!alone) return;
    recording.last = CMTimeAdd(at, CMSampleBufferGetDuration(sample));
    CheckLargest(output, recording);
}

#pragma mark - Live Photos

// What the app set of a photo output's Live Photo capture, where the output's session has attrapp's camera.
@interface ATLiveSettings : NSObject
@property (atomic) BOOL enabled, suspended, trimming, trimmingSet;
@end

@implementation ATLiveSettings
@end

// A Live Photo's movie while its pictures and sound are gathered: those of the 1.5 s before the photo and of the 1.5 s
// after it, as Apple describes a Live Photo ("what happens 1.5 seconds before and after you take a picture").
@interface ATLiveMovie : NSObject
@property (nonatomic) CMTime photo, end;                                   // on the host's clock
@property (nonatomic, strong) NSMutableArray *pictures, *sounds;          // as the session keeps them
@property (nonatomic, copy) void (^gathered)(ATLiveMovie *movie);          // called once, when it has all it will have
@property (nonatomic) BOOL closed;
@end

@implementation ATLiveMovie
@end

static const double LiveSeconds = 1.5;

static ATLiveSettings *LiveOf(AVCapturePhotoOutput *output) {
    @synchronized (ATLiveSettings.class) {
        ATLiveSettings *live = objc_getAssociatedObject(output, &LiveKey);
        if (!live) {
            live = [ATLiveSettings new];
            objc_setAssociatedObject(output, &LiveKey, live, OBJC_ASSOCIATION_RETAIN);
        }
        return live;
    }
}

// Live Photos as a phone takes them: with the photo preset, with one camera, and with no movie file output in the
// session (AVCapturePhotoOutput.h: with one, "livePhotoCaptureSupported property returns NO").
static BOOL LiveSupported(ATSession *state, NSArray<AVCaptureOutput *> *outputs) {
    if (!state.input || state.whole || ![state.preset isEqualToString:AVCaptureSessionPresetPhoto]) return NO;
    for (AVCaptureOutput *output in outputs)
        if ([output isKindOfClass:AVCaptureMovieFileOutput.class]) return NO;
    return YES;
}

// Whether the session keeps its last pictures and sound: while one of its photo outputs takes Live Photos.
static BOOL KeepsLive(ATSession *state, NSArray<AVCaptureOutput *> *outputs) {
    for (AVCaptureOutput *output in outputs) {
        if (![output isKindOfClass:AVCapturePhotoOutput.class]) continue;
        ATLiveSettings *live = objc_getAssociatedObject(output, &LiveKey);
        if (live.enabled && !live.suspended) return LiveSupported(state, outputs);
    }
    return NO;
}

// A picture's time, or a sound's.
static CMTime LiveTimeOf(id kept) {
    if ([kept isKindOfClass:NSArray.class]) return [((NSArray *)kept).firstObject CMTimeValue];
    return CMSampleBufferGetPresentationTimeStamp((__bridge CMSampleBufferRef)kept);
}

static void CloseLive(ATLiveMovie *movie) {
    @synchronized (movie) {
        if (movie.closed) return;
        movie.closed = YES;
    }
    movie.gathered(movie);
}

// A picture or a sound while the session keeps them: kept for the 1.5 s that a Live Photo's movie begins with, and given
// to each movie still gathering. A picture after a movie's end ends it.
static void Gather(ATSession *state, id kept, BOOL sound) {
    CMTime time = LiveTimeOf(kept);
    NSMutableArray<ATLiveMovie *> *ended = [NSMutableArray array];
    @synchronized (state.livePhotoMovies) {
        NSMutableArray *recent = sound ? state.liveSounds : state.livePictures;
        [recent addObject:kept];
        CMTime oldest = CMTimeSubtract(time, CMTimeMakeWithSeconds(LiveSeconds + 0.1, 600));
        while (recent.count && CMTimeCompare(LiveTimeOf(recent.firstObject), oldest) < 0) [recent removeObjectAtIndex:0];
        for (ATLiveMovie *movie in state.livePhotoMovies) {
            if (CMTimeCompare(time, movie.end) <= 0) [(sound ? movie.sounds : movie.pictures) addObject:kept];
            else if (!sound) [ended addObject:movie];
        }
        [state.livePhotoMovies removeObjectsInArray:ended];
    }
    for (ATLiveMovie *movie in ended) CloseLive(movie);
}

// The movies still gathering end now with what they have, and nothing kept is used again: when the session stops, and
// when the app suspends Live Photos, whose movies "are trimmed to the current time" and later ones begin after it.
static void EndLive(ATSession *state) {
    NSArray<ATLiveMovie *> *open;
    @synchronized (state.livePhotoMovies) {
        open = [state.livePhotoMovies copy];
        [state.livePhotoMovies removeAllObjects];
        [state.livePictures removeAllObjects];
        [state.liveSounds removeAllObjects];
    }
    for (ATLiveMovie *movie in open) CloseLive(movie);
}

// What the microphone heard, for an audio data output: given to its delegate on its queue, as AVFoundation gives it.
static void FeedSound(AVCaptureAudioDataOutput *output, CMSampleBufferRef sample) {
    id<AVCaptureAudioDataOutputSampleBufferDelegate> delegate = output.sampleBufferDelegate;
    dispatch_queue_t queue = output.sampleBufferCallbackQueue;
    if (!delegate || !queue || ![delegate respondsToSelector:@selector(captureOutput:didOutputSampleBuffer:fromConnection:)]) return;
    ATCameraConnection *connection = SoundConnectionOfOutput(output);
    CFRetain(sample);
    dispatch_async(queue, ^{
        [delegate captureOutput:output didOutputSampleBuffer:sample fromConnection:connection];
        CFRelease(sample);
    });
}

// A buffer of the microphone's: its level for the channels, and its sound to each output that takes sound.
static void Heard(ATSession *state, AudioQueueBufferRef buffer, const AudioTimeStamp *start, UInt32 frames) {
    const int16_t *samples = buffer->mAudioData;
    double sum = 0, peak = 0;
    for (UInt32 index = 0; index < frames; index++) {
        double value = samples[index] / 32768.0;
        sum += value * value;
        peak = MAX(peak, fabs(value));
    }
    HeardAverage = (float)MAX(-160.0, 10 * log10(MAX(sum / MAX(frames, 1), 1e-16)));
    HeardPeak = (float)MAX(-160.0, 20 * log10(MAX(peak, 1e-8)));
    // The audio library's clock is the host's, as the pictures' is (attrapp-audio.m), so sound and pictures line up.
    CMTime time = start && (start->mFlags & kAudioTimeStampHostTimeValid) ? CMClockMakeHostTimeFromSystemUnits(start->mHostTime)
                                                                         : CMClockGetTime(CMClockGetHostTimeClock());
    UInt32 length = frames * HeardFormat().mBytesPerFrame;
    CMBlockBufferRef block = NULL;
    CMSampleBufferRef sample = NULL;
    if (CMBlockBufferCreateWithMemoryBlock(NULL, NULL, length, NULL, NULL, 0, length, kCMBlockBufferAssureMemoryNowFlag, &block) == noErr &&
        CMBlockBufferReplaceDataBytes(buffer->mAudioData, block, 0, length) == noErr)
        CMAudioSampleBufferCreateReadyWithPacketDescriptions(NULL, block, HeardDescription(), frames, time, NULL, &sample);
    if (block) CFRelease(block);
    if (!sample) return;
    NSArray<AVCaptureOutput *> *outputs = OutputsOf(state);
    if (KeepsLive(state, outputs)) Gather(state, (__bridge id)sample, YES);
    for (AVCaptureOutput *output in outputs) {
        if (!SoundConnectionIfAny(output, state)) continue;
        if ([output isKindOfClass:AVCaptureAudioDataOutput.class]) {
            FeedSound((AVCaptureAudioDataOutput *)output, sample);
        } else if ([output isKindOfClass:AVCaptureMovieFileOutput.class]) {
            AVCaptureMovieFileOutput *movie = (AVCaptureMovieFileOutput *)output;
            ATRecording *recording = objc_getAssociatedObject(movie, &RecordingKey);
            // Once its writer writes, as for pictures: a first sound before that would begin a file of sound alone with no
            // session, and the next would be refused with an exception (camera-tests-15).
            if (!recording.writer || !recording.sound || recording.stopping || recording.paused) continue;
            CFRetain(sample);
            dispatch_async(recording.queue, ^{
                WriteSound(movie, recording, sample);
                CFRelease(sample);
            });
        }
    }
    CFRelease(sample);
}

// A session with the microphone sets the app's audio session for recording as AVFoundation's does, where the app lets it
// (automaticallyConfiguresApplicationAudioSession, YES unless set): the category PlayAndRecord, mixed with others where
// the app asked for that, and active.
static void ConfigureAudioSession(AVCaptureSession *session) {
    if (!session.usesApplicationAudioSession || !session.automaticallyConfiguresApplicationAudioSession) return;
    AVAudioSession *audio = AVAudioSession.sharedInstance;
    AVAudioSessionCategoryOptions options = audio.categoryOptions;
    if (@available(iOS 18.0, *))
        if (session.configuresApplicationAudioSessionToMixWithOthers) options |= AVAudioSessionCategoryOptionMixWithOthers;
    NSError *error = nil;
    if ((![audio.category isEqualToString:AVAudioSessionCategoryPlayAndRecord] || audio.categoryOptions != options) &&
        ![audio setCategory:AVAudioSessionCategoryPlayAndRecord withOptions:options error:&error])
        Say(@"the app's audio session could not be set for recording: %@", error.localizedDescription);
    if (![audio setActive:YES error:&error]) Say(@"the app's audio session could not be made active: %@", error.localizedDescription);
}

// The microphone heard while a session with it runs: an audio queue of AudioToolbox's, which attrapp's audio library
// serves as the device's hardware, so what is heard is what that library is told to hear (audio_device.py).
static void StartHearing(ATSession *state) {
    if (state.hearing || !state.session) return;
    ConfigureAudioSession(state.session);
    AudioStreamBasicDescription format = HeardFormat();
    AudioQueueRef queue = NULL;
    __weak ATSession *weak = state;
    OSStatus status = AudioQueueNewInputWithDispatchQueue(&queue, &format, 0, dispatch_queue_create("attrapp-camera.microphone", DISPATCH_QUEUE_SERIAL),
        ^(AudioQueueRef heard, AudioQueueBufferRef buffer, const AudioTimeStamp *start, UInt32 packets, const AudioStreamPacketDescription *descriptions) {
            // The frames by the bytes: for a format of constant size, as LPCM is, the packets may be given as 0.
            ATSession *strong = weak;
            UInt32 frames = buffer->mAudioDataByteSize / format.mBytesPerFrame;
            if (strong && strong.hearing == heard && frames) Heard(strong, buffer, start, frames);
            AudioQueueEnqueueBuffer(heard, buffer, 0, NULL);
        });
    for (int index = 0; status == noErr && index < 3; index++) {
        AudioQueueBufferRef buffer = NULL;
        status = AudioQueueAllocateBuffer(queue, 1024 * format.mBytesPerFrame, &buffer);
        if (status == noErr) status = AudioQueueEnqueueBuffer(queue, buffer, 0, NULL);
    }
    state.hearing = queue;
    if (status == noErr) status = AudioQueueStart(queue, NULL);
    if (status != noErr) {
        state.hearing = NULL;
        if (queue) AudioQueueDispose(queue, true);
        Say(@"the microphone could not be heard: %d", (int)status);
        return;
    }
    Say(@"the microphone hears what attrapp's audio library hears");
}

static void StopHearing(ATSession *state) {
    AudioQueueRef queue = state.hearing;
    if (!queue) return;
    state.hearing = NULL;
    AudioQueueStop(queue, true);
    AudioQueueDispose(queue, true);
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

static BOOL CameraAllowed(void);
static NSData *BlackLike(NSData *jpeg);

static void Picture(ATSession *state, NSDictionary *header, NSData *jpeg) {
    // Until the app may use the camera, its pictures are black and nothing is found in them.
    static atomic_bool saidBlack;
    if (!CameraAllowed()) {
        if (!atomic_exchange(&saidBlack, true)) Say(@"the app may not use the camera yet; its pictures are black");
        jpeg = BlackLike(jpeg);
        header = @{};
    }
    CGImageRef decoded = Decode(jpeg);
    if (!decoded) return;
    CGFloat zoom = CameraOf(state).videoZoomFactor;
    CGImageRef image = Zoomed(decoded, zoom);
    CGImageRelease(decoded);
    id picture = (__bridge_transfer id)image;
    CMTime time = CMClockGetTime(CMClockGetHostTimeClock());
    state.latestTime = time;
    state.latest = picture;
    state.frames += 1;
    if (state.frames == 1) Say(@"first picture, %zu x %zu, from the host", CGImageGetWidth(image), CGImageGetHeight(image));
    Show(state, picture);
    CMTime duration = CameraOf(state).activeVideoMinFrameDuration;
    NSArray<NSDictionary *> *codes = [header[@"codes"] isKindOfClass:NSArray.class] ? header[@"codes"] : @[];
    NSArray<NSDictionary *> *faces = [header[@"faces"] isKindOfClass:NSArray.class] ? header[@"faces"] : nil;   // nil: not looked for
    NSArray<NSDictionary *> *bodies = [header[@"objects"] isKindOfClass:NSArray.class] ? header[@"objects"] : nil;
    NSArray<AVCaptureOutput *> *outputs = OutputsOf(state);
    if (KeepsLive(state, outputs)) Gather(state, @[[NSValue valueWithCMTime:time], jpeg, @(zoom)], NO);
    for (AVCaptureOutput *output in outputs) {
        // Sound alone, or added with no connections and given none to the camera.
        if ([output isKindOfClass:AVCaptureAudioDataOutput.class] || !ConnectionOfOutput(output, state)) continue;
        if ([output isKindOfClass:AVCaptureVideoDataOutput.class]) FeedVideo(state, (AVCaptureVideoDataOutput *)output, image, time, duration);
        else if ([output isKindOfClass:AVCaptureMetadataOutput.class] && (codes.count || faces || bodies))
            FeedMetadata(state, (AVCaptureMetadataOutput *)output, codes, faces, bodies, time, duration);
        else if ([output isKindOfClass:AVCaptureMovieFileOutput.class]) FeedMovie((AVCaptureMovieFileOutput *)output, image, time);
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

static IMP originalDefaultDevice, originalDefaultDeviceOfType, originalDevices, originalDevicesWithMediaType, originalStatus, originalRequestAccess,
    originalWithUniqueID, originalSystemPreferred, originalUserPreferred;

// Each kind of request for a camera, said once: what the app asked for and what it was given.
static void Asked(NSString *what, AVCaptureDevice *given) {
    static NSMutableSet<NSString *> *said;
    static dispatch_once_t once;
    dispatch_once(&once, ^{ said = [NSMutableSet set]; });
    NSString *line = [NSString stringWithFormat:@"the app asked for %@: %@", what, given ? given.localizedName : @"none of attrapp's"];
    @synchronized (said) {
        if ([said containsObject:line]) return;
        [said addObject:line];
    }
    Say(@"%@", line);
}

static AVCaptureDevice *DefaultDevice(Class class, SEL selector, AVMediaType type) {
    if ([type isEqualToString:AVMediaTypeVideo]) return Back;
    if ([type isEqualToString:AVMediaTypeAudio] && TheMicrophone()) {
        Asked(@"the microphone", TheMicrophone());
        return TheMicrophone();
    }
    return ((AVCaptureDevice *(*)(Class, SEL, AVMediaType))originalDefaultDevice)(class, selector, type);
}

// The kinds of camera an iPhone with three cameras at the back has, each asked for by its type: UIKit's camera picker
// asks for the back's triple camera, as Camera does. The library answers each with its back or its front camera.
static NSArray<AVCaptureDeviceType> *BackTypes(void) {
    return @[AVCaptureDeviceTypeBuiltInWideAngleCamera, AVCaptureDeviceTypeBuiltInTripleCamera, AVCaptureDeviceTypeBuiltInDualWideCamera,
             AVCaptureDeviceTypeBuiltInDualCamera, AVCaptureDeviceTypeBuiltInUltraWideCamera, AVCaptureDeviceTypeBuiltInTelephotoCamera];
}

static NSArray<AVCaptureDeviceType> *FrontTypes(void) {
    return @[AVCaptureDeviceTypeBuiltInWideAngleCamera, AVCaptureDeviceTypeBuiltInTrueDepthCamera];
}

static AVCaptureDevice *DefaultDeviceOfType(Class class, SEL selector, AVCaptureDeviceType deviceType, AVMediaType type, AVCaptureDevicePosition position) {
    AVCaptureDevice *given = nil;
    if (!type || [type isEqualToString:AVMediaTypeVideo]) {
        if (position == AVCaptureDevicePositionFront && [FrontTypes() containsObject:deviceType]) given = Front;
        else if (position != AVCaptureDevicePositionFront && [BackTypes() containsObject:deviceType]) given = Back;
        else if (position == AVCaptureDevicePositionUnspecified && [FrontTypes() containsObject:deviceType]) given = Front;
    }
    if ((!type || [type isEqualToString:AVMediaTypeAudio]) && IsMicrophoneType(deviceType)) given = TheMicrophone();
    Asked([NSString stringWithFormat:@"%@ (%@, position %ld)", deviceType, type ?: @"any media", (long)position], given);
    return given ?: ((AVCaptureDevice *(*)(Class, SEL, AVCaptureDeviceType, AVMediaType, AVCaptureDevicePosition))originalDefaultDeviceOfType)(class, selector, deviceType, type, position);
}

// A camera by the identifier an app kept of it, and the one the system prefers, as a phone answers them.
static AVCaptureDevice *DeviceWithUniqueID(Class class, SEL selector, NSString *identifier) {
    AVCaptureDevice *given = [identifier isEqualToString:Back.uniqueID] ? Back : [identifier isEqualToString:Front.uniqueID] ? Front : nil;
    if (!given && TheMicrophone() && [identifier isEqualToString:TheMicrophone().uniqueID]) given = TheMicrophone();
    Asked([NSString stringWithFormat:@"the camera %@", identifier], given);
    return given ?: ((AVCaptureDevice *(*)(Class, SEL, NSString *))originalWithUniqueID)(class, selector, identifier);
}

static AVCaptureDevice *SystemPreferred(Class class, SEL selector) {
    Asked(@"the system's preferred camera", Back);
    return Back;
}

static AVCaptureDevice *UserPreferred(Class class, SEL selector) {
    Asked(@"the user's preferred camera", Back);
    return Back;
}

static NSArray<AVCaptureDevice *> *Devices(Class class, SEL selector) {
    NSArray<AVCaptureDevice *> *others = ((NSArray *(*)(Class, SEL))originalDevices)(class, selector) ?: @[];
    NSArray<AVCaptureDevice *> *ours = TheMicrophone() ? @[Back, Front, TheMicrophone()] : @[Back, Front];
    return [ours arrayByAddingObjectsFromArray:others];
}

static NSArray<AVCaptureDevice *> *DevicesWithMediaType(Class class, SEL selector, AVMediaType type) {
    if ([type isEqualToString:AVMediaTypeVideo]) return @[Back, Front];
    if ([type isEqualToString:AVMediaTypeAudio] && TheMicrophone()) return @[TheMicrophone()];
    return ((NSArray *(*)(Class, SEL, AVMediaType))originalDevicesWithMediaType)(class, selector, type);
}

static AVAuthorizationStatus Status(Class class, SEL selector, AVMediaType type) {
    AVAuthorizationStatus given;
    if ([type isEqualToString:AVMediaTypeVideo] && GivenAccess(&given)) return given;
    return ((AVAuthorizationStatus (*)(Class, SEL, AVMediaType))originalStatus)(class, selector, type);
}

static void RequestAccess(Class class, SEL selector, AVMediaType type, void (^handler)(BOOL)) {
    AVAuthorizationStatus given;
    if ([type isEqualToString:AVMediaTypeVideo] && GivenAccess(&given)) {
        BOOL granted = given == AVAuthorizationStatusAuthorized;
        Say(@"the app asked for the camera; %@", granted ? @"granted" : @"not granted (ATTRAPP_CAMERA_ACCESS)");
        if (handler) dispatch_async(dispatch_get_global_queue(QOS_CLASS_USER_INITIATED, 0), ^{ handler(granted); });
        return;
    }
    if ([type isEqualToString:AVMediaTypeVideo]) {
        Say(@"the app asked for the camera; the device's tccd answers");
        void (^told)(BOOL) = handler;
        handler = ^(BOOL granted) {
            Say(@"the device answered the camera question: %@", granted ? @"allowed" : @"not allowed");
            if (told) told(granted);
        };
    }
    ((void (*)(Class, SEL, AVMediaType, void (^)(BOOL)))originalRequestAccess)(class, selector, type, handler);
}

// Whether the app may use the camera now. Once it may, it is not asked again: TCC ends an app whose access is taken away.
static BOOL CameraAllowed(void) {
    static atomic_bool allowed;
    if (atomic_load(&allowed)) return YES;
    if ([AVCaptureDevice authorizationStatusForMediaType:AVMediaTypeVideo] != AVAuthorizationStatusAuthorized) return NO;
    atomic_store(&allowed, true);
    return YES;
}

// A black picture of the host's picture's size, as a JPEG: what the camera gives until the app may use it.
static NSData *BlackLike(NSData *jpeg) {
    static NSData *black;
    static size_t blackWidth, blackHeight;
    CGImageSourceRef source = CGImageSourceCreateWithData((__bridge CFDataRef)jpeg, NULL);
    NSDictionary *properties = source ? CFBridgingRelease(CGImageSourceCopyPropertiesAtIndex(source, 0, NULL)) : nil;
    if (source) CFRelease(source);
    size_t width = [properties[(id)kCGImagePropertyPixelWidth] unsignedLongValue], height = [properties[(id)kCGImagePropertyPixelHeight] unsignedLongValue];
    if (!width || !height) return nil;
    @synchronized (ATSession.class) {
        if (black && blackWidth == width && blackHeight == height) return black;
        CGColorSpaceRef space = CGColorSpaceCreateDeviceRGB();
        CGContextRef context = CGBitmapContextCreate(NULL, width, height, 8, 0, space, (CGBitmapInfo)kCGImageAlphaNoneSkipLast);
        CGColorSpaceRelease(space);
        if (!context) return nil;
        CGContextSetRGBFillColor(context, 0, 0, 0, 1);
        CGContextFillRect(context, CGRectMake(0, 0, width, height));
        CGImageRef image = CGBitmapContextCreateImage(context);
        CGContextRelease(context);
        NSMutableData *data = [NSMutableData data];
        CGImageDestinationRef destination = image ? CGImageDestinationCreateWithData((__bridge CFMutableDataRef)data, CFSTR("public.jpeg"), 1, NULL) : NULL;
        if (destination) {
            CGImageDestinationAddImage(destination, image, NULL);
            CGImageDestinationFinalize(destination);
            CFRelease(destination);
        }
        CGImageRelease(image);
        black = data.length ? data : nil;
        blackWidth = width;
        blackHeight = height;
        return black;
    }
}

// VisionKit's DataScannerViewController asks VisionKitCore whether the device can scan, and VisionKitCore answers from
// a Neural Engine and MobileGestalt's still-camera, neither of which a Simulator has (vk_deviceSupportsDataScanning).
// With attrapp's camera it can: the scanner's Vision requests run on the CPU (below).
static IMP originalScanningSupported;

static BOOL ScanningSupported(Class class, SEL selector) {
    Say(@"VisionKit asked whether this device can scan; yes, with attrapp's camera");
    return YES;
}

// Vision's models run on a phone's Neural Engine or GPU. In a Simulator some of Vision's work cannot be done on the GPU
// ("Could not create inference context", Vision's error 9): VisionKit's scanner's among it (camera-views-64). With
// attrapp's camera in the app, a Vision request that has not been given devices of its own is given the CPU for each
// of its stages just before it runs, as an app's own code would with -setComputeDevice:forComputeStage:. And on the CPU
// Vision's barcode detection of revisions 3 and 4 finds nothing in a Simulator, where revisions 1 and 2 read the code
// from the same frame (camera-views-81), so a barcode request for a later revision runs as revision 2, with those of
// its symbologies that revision 2 reads.
static IMP originalPerformInContext;

static void AsRevisionTwo(id request) {
    Class barcodes = objc_getClass("VNDetectBarcodesRequest");
    if (!barcodes || ![request isKindOfClass:barcodes] || [[request valueForKey:@"revision"] unsignedIntegerValue] <= 2) return;
    NSArray *asked = [request valueForKey:@"symbologies"];
    [request setValue:@2 forKey:@"revision"];
    NSArray *read = ((id (*)(id, SEL, NSError **))objc_msgSend)(request, NSSelectorFromString(@"supportedSymbologiesAndReturnError:"), NULL);
    if (asked.count) [request setValue:[asked filteredArrayUsingPredicate:[NSPredicate predicateWithFormat:@"SELF IN %@", read ?: @[]]] forKey:@"symbologies"];
    static BOOL said;
    if (!said) Say(@"Vision's barcode detection runs as revision 2, reading %@", [[request valueForKey:@"symbologies"] componentsJoinedByString:@" "]);
    said = YES;
}

static BOOL PerformInContext(id request, SEL selector, id context, NSError **error) {
    @try {
        AsRevisionTwo(request);
        Class cpu = objc_getClass("MLCPUComputeDevice");
        if (cpu && ![[request valueForKey:@"computeStageDeviceAssignments"] count]) {
            NSDictionary *supported = ((id (*)(id, SEL, NSError **))objc_msgSend)(request, NSSelectorFromString(@"supportedComputeStageDevicesAndReturnError:"), NULL);
            for (id stage in supported)
                for (id device in supported[stage])
                    if ([device isKindOfClass:cpu])
                        ((void (*)(id, SEL, id, id))objc_msgSend)(request, NSSelectorFromString(@"setComputeDevice:forComputeStage:"), device, stage);
            static NSMutableSet<Class> *said;
            @synchronized (cpu) {
                if (!said) said = [NSMutableSet set];
                if (![said containsObject:[request class]]) Say(@"Vision's %@ runs on the CPU", NSStringFromClass([request class]));
                [said addObject:[request class]];
            }
        }
    } @catch (NSException *exception) {
        Say(@"Vision's %@ could not be given the CPU: %@", NSStringFromClass([request class]), exception.reason);
    }
    return ((BOOL (*)(id, SEL, id, NSError **))originalPerformInContext)(request, selector, context, error);
}

// AVCaptureDeviceRotationCoordinator tells an app how far to turn a camera's preview and its captures to have them level
// with the horizon, from how the phone is held, and AVFoundation's coordinator answers 0 for a camera it does not know; VisionKit's
// scanner turns its frames and its preview by it (camera-views-94). For attrapp's cameras it answers from how the app's
// scene is turned, as for a phone held that way: upright, 90 degrees.
static IMP originalHorizonPreview, originalHorizonCapture;

static CGFloat HorizonAngle(AVCaptureDevice *camera) {
    static UIInterfaceOrientation orientation = UIInterfaceOrientationPortrait;      // as last seen on the main thread
    if (NSThread.isMainThread)
        for (UIScene *scene in UIApplication.sharedApplication.connectedScenes)
            if ([scene isKindOfClass:UIWindowScene.class] && scene.activationState == UISceneActivationStateForegroundActive)
                orientation = ((UIWindowScene *)scene).effectiveGeometry.interfaceOrientation;
    BOOL front = camera.position == AVCaptureDevicePositionFront;
    switch (orientation) {
        case UIInterfaceOrientationLandscapeRight: return front ? 180 : 0;
        case UIInterfaceOrientationLandscapeLeft: return front ? 0 : 180;
        case UIInterfaceOrientationPortraitUpsideDown: return 270;
        default: return 90;
    }
}

static CGFloat HorizonPreview(AVCaptureDeviceRotationCoordinator *coordinator, SEL selector) {
    if ([coordinator.device isKindOfClass:ATCameraDevice.class]) return HorizonAngle(coordinator.device);
    return ((CGFloat (*)(id, SEL))originalHorizonPreview)(coordinator, selector);
}

static CGFloat HorizonCapture(AVCaptureDeviceRotationCoordinator *coordinator, SEL selector) {
    if ([coordinator.device isKindOfClass:ATCameraDevice.class]) return HorizonAngle(coordinator.device);
    return ((CGFloat (*)(id, SEL))originalHorizonCapture)(coordinator, selector);
}

// AVCaptureDeviceDiscoverySession.

static IMP originalDiscovery, originalDiscoveredDevices;

static AVCaptureDeviceDiscoverySession *Discovery(Class class, SEL selector, NSArray<AVCaptureDeviceType> *types, AVMediaType type, AVCaptureDevicePosition position) {
    Asked([NSString stringWithFormat:@"a discovery of %@ (%@, position %ld)", [types componentsJoinedByString:@" "], type ?: @"any media", (long)position], nil);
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
    if (TheMicrophone() && [types indexOfObjectPassingTest:^BOOL(AVCaptureDeviceType each, NSUInteger index, BOOL *stop) { return IsMicrophoneType(each); }] != NSNotFound &&
        (!type.length || [type isEqualToString:AVMediaTypeAudio]) &&
        ![found containsObject:TheMicrophone()])
        found = [@[TheMicrophone()] arrayByAddingObjectsFromArray:found];
    if (type.length && ![type isEqualToString:AVMediaTypeVideo]) return found;
    BOOL back = [types firstObjectCommonWithArray:BackTypes()] != nil, front = [types firstObjectCommonWithArray:FrontTypes()] != nil;
    NSMutableArray<AVCaptureDevice *> *devices = [NSMutableArray array];
    if (back && position != AVCaptureDevicePositionFront) [devices addObject:Back];
    if (front && position != AVCaptureDevicePositionBack) [devices addObject:Front];
    return [devices arrayByAddingObjectsFromArray:found];
}

// AVCaptureDeviceInput.

static IMP originalInputWithDevice, originalInitWithDevice;

// The microphone's input, as AVFoundation makes it: none where the device says the app may not use the microphone (the
// question is the device's own, its tccd's, as on a phone).
static id MicrophoneInput(NSError **error) {
    AVAuthorizationStatus status = [AVCaptureDevice authorizationStatusForMediaType:AVMediaTypeAudio];
    if (status == AVAuthorizationStatusDenied || status == AVAuthorizationStatusRestricted) {
        Say(@"the app may not use the microphone; no input");
        if (error) *error = [NSError errorWithDomain:AVFoundationErrorDomain code:AVErrorApplicationIsNotAuthorizedToUseDevice userInfo:nil];
        return nil;
    }
    return [ATMicrophoneInput make];
}

// A camera's input, as AVFoundation makes one (AVCaptureInput.h): none where the app may not use the camera, and where
// the question has not been answered, the question asked on the app's behalf. Its pictures are black until the camera
// is allowed (AVCaptureDevice.h).
static id CameraInput(ATCameraDevice *device, NSError **error) {
    AVAuthorizationStatus status = [AVCaptureDevice authorizationStatusForMediaType:AVMediaTypeVideo];
    if (status == AVAuthorizationStatusDenied || status == AVAuthorizationStatusRestricted) {
        Say(@"the app may not use the camera; no input");
        if (error) *error = [NSError errorWithDomain:AVFoundationErrorDomain code:AVErrorApplicationIsNotAuthorizedToUseDevice userInfo:nil];
        return nil;
    }
    if (status == AVAuthorizationStatusNotDetermined) [AVCaptureDevice requestAccessForMediaType:AVMediaTypeVideo completionHandler:^(BOOL granted) {}];
    return [ATCameraInput with:device];
}

static id InputWithDevice(Class class, SEL selector, AVCaptureDevice *device, NSError **error) {
    if ([device isKindOfClass:ATCameraDevice.class]) return CameraInput((ATCameraDevice *)device, error);
    if ([device isKindOfClass:ATMicrophone.class]) return MicrophoneInput(error);
    return ((id (*)(Class, SEL, AVCaptureDevice *, NSError **))originalInputWithDevice)(class, selector, device, error);
}

// An init: it takes the object it is sent to and gives back the one it makes, as ARC's rules for inits say; written
// as a plain function it gave back one too few, and the input was freed while its session held it (camera-run-2).
typedef id (*DeviceInit)(id NS_RELEASES_ARGUMENT, SEL, AVCaptureDevice *, NSError **) NS_RETURNS_RETAINED;
static id InitWithDevice(id NS_RELEASES_ARGUMENT input, SEL selector, AVCaptureDevice *device, NSError **error) NS_RETURNS_RETAINED;
static id InitWithDevice(id NS_RELEASES_ARGUMENT input, SEL selector, AVCaptureDevice *device, NSError **error) {
    if ([device isKindOfClass:ATCameraDevice.class] || [device isKindOfClass:ATMicrophone.class]) {
        (void)CFBridgingRetain(input);               // AVFoundation's input, never initialized: kept, not deallocated half made
        return [device isKindOfClass:ATMicrophone.class] ? MicrophoneInput(error) : CameraInput((ATCameraDevice *)device, error);
    }
    return ((DeviceInit)originalInitWithDevice)(input, selector, device, error);
}

// AVCaptureSession.

static IMP originalCanAddInput, originalAddInput, originalRemoveInput, originalInputs, originalCanAddOutput, originalAddOutput, originalRemoveOutput,
    originalOutputs, originalStart, originalStop, originalIsRunning, originalSetPreset, originalPreset, originalCanSetPreset, originalIsInterrupted,
    originalAddInputWithNoConnections, originalAddOutputWithNoConnections;


static BOOL CanAddInput(AVCaptureSession *session, SEL selector, AVCaptureInput *input) {
    if ([input isKindOfClass:ATCameraInput.class]) {
        ATSession *state = StateOf(session);
        if (!IsMultiCam(session)) return state.input == nil;
        // A multi-camera session takes each camera once; a phone's takes the cameras of a set that it supports together
        // (-[AVCaptureMultiCamSession _canAddInput:failureReason:], camera-views-154), and the back and the front are one.
        for (ATSession *share in SharesOf(state))
            if (share.input == input || share.input.device == ((ATCameraInput *)input).device) return NO;
        return YES;
    }
    if ([input isKindOfClass:ATMicrophoneInput.class]) return StateOf(session).microphone == nil;
    return ((BOOL (*)(id, SEL, id))originalCanAddInput)(session, selector, input);
}

// A camera in a multi-camera session: a share of the session of its own, with its own link to the host and its own
// pictures, for the outputs and preview layers that the app connects to that camera. The first camera put in also has
// those added with their connections, as Watch says.
static void AddShare(ATSession *state, ATCameraInput *input) {
    AVCaptureSession *session = state.session;
    ATSession *share = NewState(session);
    share.whole = state;
    share.input = input;
    share.preset = AVCaptureSessionPresetInputPriority;
    BOOL first;
    [session willChangeValueForKey:@"inputs"];
    @synchronized (state.shares) {
        first = state.shares.count == 0;
        [state.shares addObject:share];
    }
    [session didChangeValueForKey:@"inputs"];
    if (first) {
        for (AVCaptureOutput *output in session.outputs)
            if (!Explicit(output) && Recall(output, &OutputKey) == state) Remember(output, &OutputKey, share);
        for (AVCaptureVideoPreviewLayer *layer in state.layers.allObjects) {
            if (Explicit(layer)) continue;
            [state.layers removeObject:layer];
            [share.layers addObject:layer];
            Remember(layer, &LayerKey, share);
        }
    }
    Say(@"the %@ is in a multi-camera session", input.description);
    if (state.running) {
        share.running = YES;
        dispatch_async(share.queue, ^{ Run(share); });
    }
}


// A camera taken out of a multi-camera session: its link closed, its movies finished and its connections gone with it,
// as AVFoundation removes a port's connections with its input.
static void RemoveShare(ATSession *state, ATSession *share) {
    AVCaptureSession *session = state.session;
    share.running = NO;
    @synchronized (share) {
        if (share.link >= 0) shutdown(share.link, SHUT_RDWR);
    }
    FinishRecordings(share);
    for (AVCaptureOutput *output in OutputsOf(share)) {
        objc_setAssociatedObject(output, &ConnectionKey, nil, OBJC_ASSOCIATION_RETAIN);
        objc_setAssociatedObject(output, &ExplicitKey, @YES, OBJC_ASSOCIATION_RETAIN);
        Remember(output, &OutputKey, state);
    }
    for (AVCaptureVideoPreviewLayer *layer in share.layers.allObjects) {
        objc_setAssociatedObject(layer, &ConnectionKey, nil, OBJC_ASSOCIATION_RETAIN);
        objc_setAssociatedObject(layer, &ExplicitKey, @YES, OBJC_ASSOCIATION_RETAIN);
        [state.layers addObject:layer];
        Remember(layer, &LayerKey, state);
    }
    [session willChangeValueForKey:@"inputs"];
    @synchronized (state.shares) { [state.shares removeObject:share]; }
    [session didChangeValueForKey:@"inputs"];
    Say(@"the %@ left the multi-camera session after %lu pictures", share.input.description, (unsigned long)share.frames);
}

static void AddInput(AVCaptureSession *session, SEL selector, AVCaptureInput *input) {
    if ([input isKindOfClass:ATMicrophoneInput.class]) {
        ATSession *state = StateOf(session);
        [session willChangeValueForKey:@"inputs"];
        state.microphone = (ATMicrophoneInput *)input;
        [session didChangeValueForKey:@"inputs"];
        Say(@"the microphone is in a session");
        if (state.running) StartHearing(state);
        return;
    }
    if (![input isKindOfClass:ATCameraInput.class]) {
        ((void (*)(id, SEL, id))originalAddInput)(session, selector, input);
        return;
    }
    ATSession *state = StateOf(session);
    if (IsMultiCam(session)) {
        if (!ShareOfInput(state, input)) AddShare(state, (ATCameraInput *)input);
        return;
    }
    [session willChangeValueForKey:@"inputs"];
    state.input = (ATCameraInput *)input;
    [session didChangeValueForKey:@"inputs"];
    // A preview whose connection adjusts its mirroring follows the camera, as AVFoundation's does: mirrored for the
    // front camera, not for the back, also when the app turns from one to the other.
    for (AVCaptureVideoPreviewLayer *layer in state.layers.allObjects) {
        ATCameraConnection *connection = objc_getAssociatedObject(layer, &ConnectionKey);
        if (connection.automaticallyAdjustsVideoMirroring) connection.videoMirrored = CameraOf(state).position == AVCaptureDevicePositionFront;
    }
    Say(@"the %@ is in a session", input.description);
    if (state.running) Send(state, @{@"start": StartOf(state)});
}

// An input put in with no connections: attrapp's camera and microphone are put in as by addInput:, and the outputs and
// preview layers that the app adds with none have only the connections it adds.
static void AddInputWithNoConnections(AVCaptureSession *session, SEL selector, AVCaptureInput *input) {
    if (![input isKindOfClass:ATCameraInput.class] && ![input isKindOfClass:ATMicrophoneInput.class]) {
        ((void (*)(id, SEL, id))originalAddInputWithNoConnections)(session, selector, input);
        return;
    }
    if (!CanAddInput(session, @selector(canAddInput:), input))
        [NSException raise:NSInvalidArgumentException format:@"*** -[AVCaptureSession addInputWithNoConnections:] Can't add %@ to the session", input];
    AddInput(session, @selector(addInput:), input);
}

static void RemoveInput(AVCaptureSession *session, SEL selector, AVCaptureInput *input) {
    ATSession *state = StateOf(session);
    if (input && input == state.microphone) {
        StopHearing(state);
        [session willChangeValueForKey:@"inputs"];
        state.microphone = nil;
        [session didChangeValueForKey:@"inputs"];
        return;
    }
    if (input && input == state.input) {
        [session willChangeValueForKey:@"inputs"];
        state.input = nil;
        [session didChangeValueForKey:@"inputs"];
        return;
    }
    ATSession *share = input ? ShareOfInput(state, input) : nil;
    if (share) {
        RemoveShare(state, share);
        return;
    }
    ((void (*)(id, SEL, id))originalRemoveInput)(session, selector, input);
}

static NSArray<AVCaptureInput *> *Inputs(AVCaptureSession *session, SEL selector) {
    NSMutableArray<AVCaptureInput *> *inputs = [((NSArray *(*)(id, SEL))originalInputs)(session, selector) ?: @[] mutableCopy];
    ATSession *state = StateOf(session);
    if (state.input) [inputs addObject:state.input];
    for (ATSession *share in SharesOf(state)) [inputs addObject:share.input];
    if (state.microphone) [inputs addObject:state.microphone];
    return inputs;
}

static BOOL CanAddOutput(AVCaptureSession *session, SEL selector, AVCaptureOutput *output) {
    if (((BOOL (*)(id, SEL, id))originalCanAddOutput)(session, selector, output)) return YES;
    ATSession *state = StateOf(session);
    @synchronized (state.outputs) {
        return ![state.outputs containsObject:output];
    }
}

// An output added to a session: AVFoundation's where it takes it, else kept by the library. It shows the session's
// camera, in a multi-camera session the first camera put in.
static void Keep(AVCaptureSession *session, AVCaptureOutput *output, IMP original, SEL selector) {
    ATSession *state = StateOf(session);
    @try {
        ((void (*)(id, SEL, id))original)(session, selector, output);
    } @catch (NSException *exception) {
        Say(@"AVFoundation would not add %@ (%@); the library keeps it", output.class, exception.reason);
    }
    NSArray<AVCaptureOutput *> *taken = ((NSArray *(*)(id, SEL))originalOutputs)(session, @selector(outputs)) ?: @[];
    @synchronized (state.outputs) {
        if (![taken containsObject:output] && ![state.outputs containsObject:output]) [state.outputs addObject:output];
    }
    Remember(output, &OutputKey, Explicit(output) ? state : (SharesOf(state).firstObject ?: state));
}

static void AddOutput(AVCaptureSession *session, SEL selector, AVCaptureOutput *output) {
    objc_setAssociatedObject(output, &ExplicitKey, nil, OBJC_ASSOCIATION_RETAIN);
    Keep(session, output, originalAddOutput, selector);
}

static void AddOutputWithNoConnections(AVCaptureSession *session, SEL selector, AVCaptureOutput *output) {
    objc_setAssociatedObject(output, &ExplicitKey, @YES, OBJC_ASSOCIATION_RETAIN);
    Keep(session, output, originalAddOutputWithNoConnections, selector);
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
    if (!HasLibraryDevices(state)) {
        ((void (*)(id, SEL))originalStart)(session, selector);
        return;
    }
    if (state.running) return;
    [session willChangeValueForKey:@"running"];
    state.running = YES;
    [session didChangeValueForKey:@"running"];
    if (state.input) {
        Say(@"the session runs with the %@; pictures from %@", CameraOf(state).localizedName, Address());
        dispatch_async(state.queue, ^{ Run(state); });
    }
    for (ATSession *share in SharesOf(state)) {
        share.running = YES;
        Say(@"the multi-camera session runs with the %@; pictures from %@", CameraOf(share).localizedName, Address());
        dispatch_async(share.queue, ^{ Run(share); });
    }
    if (state.microphone) StartHearing(state);
    [NSNotificationCenter.defaultCenter postNotificationName:AVCaptureSessionDidStartRunningNotification object:session];
}

static void Stop(AVCaptureSession *session, SEL selector) {
    ATSession *state = StateOf(session);
    if (!HasLibraryDevices(state)) {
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
    for (ATSession *share in SharesOf(state)) {
        share.running = NO;
        @synchronized (share) {
            if (share.link >= 0) shutdown(share.link, SHUT_RDWR);
        }
        Say(@"the %@ stopped after %lu pictures", CameraOf(share).localizedName, (unsigned long)share.frames);
    }
    StopHearing(state);
    FinishRecordings(state);
    // "By default, Live Photo capture is resumed when the session stops"; the movies still gathering end.
    for (AVCaptureOutput *output in OutputsOf(state))
        if ([output isKindOfClass:AVCapturePhotoOutput.class] && !((AVCapturePhotoOutput *)output).preservesLivePhotoCaptureSuspendedOnSessionStop)
            ((ATLiveSettings *)objc_getAssociatedObject(output, &LiveKey)).suspended = NO;
    EndLive(state);
    if (state.input) Say(@"the session stopped after %lu pictures", (unsigned long)state.frames);
    [NSNotificationCenter.defaultCenter postNotificationName:AVCaptureSessionDidStopRunningNotification object:session];
}

static BOOL IsRunning(AVCaptureSession *session, SEL selector) {
    ATSession *state = StateOf(session);
    return HasLibraryDevices(state) ? state.running : ((BOOL (*)(id, SEL))originalIsRunning)(session, selector);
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
    return HasLibraryDevices(StateOf(session)) ? NO : ((BOOL (*)(id, SEL))originalIsInterrupted)(session, selector);
}

// UIKit's camera picker is CameraUI's camera, whose capture engine changes its session by commands: one to choose
// the mode and the camera, one to take a photo, and so on. In the Simulator's CameraUI each command keeps its code,
// but the engine's -_executeCommand:withContext: only writes "Executing command" to the log, so its session never
// gets a camera; and its start writes "Calling -[AVCaptureSession startRunning]" without calling it. With attrapp's
// camera in the app the engine runs each command, and then its subcommands, as it does on a phone, each with its
// context brought up to date by the engine's own -_updateContext: (the session's inputs, outputs, controls and
// preview layers; nothing else calls it, and without it a photo is asked of no output at all), and a session
// with attrapp's camera in it is started and stopped with the engine. CameraUI is loaded when the picker is first
// shown; its engine makes its session before it runs a command, so the engine is switched on when a session is made.

static IMP originalSessionInit, originalExecuteCommand, originalEngineStart, originalEngineStop, originalPostRuntimeError,
    originalPreviewSetLayer;

static AVCaptureSession *EngineSession(id engine) {
    return ((id (*)(id, SEL))objc_msgSend)(engine, NSSelectorFromString(@"_captureSession"));
}

static void EngineStart(id engine, SEL selector, NSInteger retries, double interval, NSString *reason, void (^completion)(void)) {
    AVCaptureSession *session = EngineSession(engine);
    ((void (*)(id, SEL, NSInteger, double, id, id))originalEngineStart)(engine, selector, retries, interval, reason, nil);
    if (StateOf(session).input && !session.isRunning) [session startRunning];
    if (completion) completion();
}

static void EngineStop(id engine, SEL selector, id completion) {
    ((void (*)(id, SEL, id))originalEngineStop)(engine, selector, completion);
    AVCaptureSession *session = EngineSession(engine);
    dispatch_queue_t queue = ((id (*)(id, SEL))objc_msgSend)(engine, NSSelectorFromString(@"_captureSessionQueue"));
    if (session && queue) dispatch_async(queue, ^{
        if (StateOf(session).input && session.isRunning) [session stopRunning];
    });
}

// The Simulator's CAMPreviewView makes no CAMVideoPreviewView, the view its -setVideoPreviewLayer: hands the session's
// preview layer to; in its place it has a grey background, a white border and a label, "Live Preview". With attrapp's
// camera it gets CameraUI's own CAMVideoPreviewView, which its layout puts in the viewport as on a phone, and the
// three are undone: the background is the black its initializer sets first, the border is gone, the label hidden.
static void GiveVideoPreviewView(UIView *preview) {
    Ivar video = class_getInstanceVariable(object_getClass(preview), "_videoPreviewView");
    Class kind = objc_getClass("CAMVideoPreviewView");
    if (!video || !kind || object_getIvar(preview, video)) return;
    UIView *view = [[kind alloc] initWithFrame:preview.bounds];
    object_setIvar(preview, video, view);
    [preview insertSubview:view atIndex:0];
    Ivar label = class_getInstanceVariable(object_getClass(preview), "__simulatorLabel");
    [(UIView *)(label ? object_getIvar(preview, label) : nil) setHidden:YES];
    preview.backgroundColor = UIColor.blackColor;
    preview.layer.borderWidth = 0;
    [preview setNeedsLayout];
    Say(@"CameraUI's viewfinder shows the session's preview layer");
}

static void PreviewSetLayer(UIView *preview, SEL selector, CALayer *layer) {
    if (layer) GiveVideoPreviewView(preview);
    ((void (*)(id, SEL, id))originalPreviewSetLayer)(preview, selector, layer);
}

// A session's configuration also goes to the Simulator's own capture session, which has no camera and reports that
// as a runtime error (-12782); CameraUI then closes its viewfinder. A session with attrapp's camera does not pass it on,
// except the error that a multi-camera session gives itself for a camera whose active format it will not run (-11873).
static void PostRuntimeError(AVCaptureSession *session, SEL selector, NSError *error) {
    ATSession *state = StateOf(session);
    if (!HasLibraryDevices(state) || ([error.domain isEqualToString:AVFoundationErrorDomain] && error.code == AVErrorUnsupportedDeviceActiveFormat)) {
        ((void (*)(id, SEL, id))originalPostRuntimeError)(session, selector, error);
        return;
    }
    if (!state.errorSaid) Say(@"the Simulator's own capture failed (%@ %ld); not passed on: the session has attrapp's camera", error.domain, (long)error.code);
    state.errorSaid = YES;
}

static void ExecuteCommand(id engine, SEL selector, id command, id context) {
    ((void (*)(id, SEL, id, id))originalExecuteCommand)(engine, selector, command, context);
    @try {
        SEL update = NSSelectorFromString(@"_updateContext:");
        if ([engine respondsToSelector:update]) ((void (*)(id, SEL, id))objc_msgSend)(engine, update, context);
        ((void (*)(id, SEL, id))objc_msgSend)(command, @selector(executeWithContext:), context);
    } @catch (NSException *exception) {
        Say(@"CameraUI's %@ raised %@: %@", NSStringFromClass([command class]), exception.name, exception.reason);
    }
    NSArray *subcommands = [command respondsToSelector:@selector(subcommands)] ? [command valueForKey:@"subcommands"] : nil;
    for (id subcommand in subcommands) ((void (*)(id, SEL, id, id))objc_msgSend)(engine, selector, subcommand, context);
}

// The engine is its photos' delegate, but the Simulator's CameraUI leaves out its -captureOutput:didFinishProcessingPhoto:
// error: and the initializer of the result it makes there, so a photo stops at the engine and the shutter does nothing
// more. With attrapp's camera the engine gets that one step: a CAMStillImageCaptureResult with the photo, its metadata,
// the request's persistence identifier and the coordination the engine's own -_coordinationInfoForRequest:photo: works
// out, for the request it registered under the photo's identifier, handed on its results queue to each of its
// capture services that takes one (CUCaptureController), as its -captureOutput:didCapturePhotoForResolvedSettings:
// tells them of the photo before. What the photo becomes from there, the review and what the app is given, is
// CameraUI's own.
static void EngineFinishedPhoto(id engine, SEL selector, AVCapturePhotoOutput *output, AVCapturePhoto *photo, NSError *error) {
    dispatch_queue_t results = ((id (*)(id, SEL))objc_msgSend)(engine, NSSelectorFromString(@"_captureResultsQueue"));
    if (!results) return;
    dispatch_async(results, ^{
        @try {
            NSDictionary *registered = ((id (*)(id, SEL))objc_msgSend)(engine, NSSelectorFromString(@"_resultsQueueRegisteredStillImageRequests"));
            id request = [registered[@(photo.resolvedSettings.uniqueID)] valueForKey:@"request"];
            SEL complete = NSSelectorFromString(@"stillImageRequest:didCompleteStillImageCaptureWithResult:");
            SEL services = NSSelectorFromString(@"_enumerateCaptureServicesUsingBlock:");
            Class kind = objc_getClass("CAMStillImageCaptureResult");
            if (!request || !kind || ![engine respondsToSelector:services]) {
                Say(@"CameraUI's engine has no request for photo %lld; the photo goes no further", photo.resolvedSettings.uniqueID);
                return;
            }
            id result = [kind new];
            [result setValue:photo forKey:@"capturePhoto"];
            [result setValue:photo.metadata forKey:@"metadata"];
            [result setValue:error forKey:@"error"];
            [result setValue:[NSDate date] forKey:@"captureDate"];
            [result setValue:[request valueForKey:@"persistenceUUID"] forKey:@"persistenceUUID"];
            SEL coordination = NSSelectorFromString(@"_coordinationInfoForRequest:photo:");
            [result setValue:((id (*)(id, SEL, id, id))objc_msgSend)(engine, coordination, request, photo) forKey:@"coordinationInfo"];
            __block NSUInteger told = 0;
            ((void (*)(id, SEL, id))objc_msgSend)(engine, services, ^(id service) {
                if (![service respondsToSelector:complete]) return;
                ((void (*)(id, SEL, id, id))objc_msgSend)(service, complete, request, result);
                told++;
            });
            if (!told) Say(@"none of CameraUI's capture services takes photo %lld", photo.resolvedSettings.uniqueID);
        } @catch (NSException *exception) {
            Say(@"CameraUI's engine could not hand on photo %lld: %@: %@", photo.resolvedSettings.uniqueID, exception.name, exception.reason);
        }
    });
}

// What the camera view controller tells its client of a photo, the picker among them, it gathers in a dictionary whose
// keys CameraUI exports (CAMCameraViewControllerPreviewImage and the like); the picker reviews the preview image, and
// gives the app the full-size image, its data and the metadata, through PhotoLibrary. The Simulator's
// -_clientPropertiesForStillImageWithURL:… returns the dictionary empty, and is given no preview surface. For a photo
// of attrapp's camera the dictionary is filled from what the method is given and from the photo: its preview, the
// photo itself and its file data, its metadata and date, and the capture's mode, orientation and identifiers.
static IMP originalClientProperties;

static NSString *CameraUIKey(const char *name) {
    NSString *__unsafe_unretained *key = (NSString *__unsafe_unretained *)dlsym(RTLD_DEFAULT, name);
    return key ? *key : nil;
}

static NSDictionary *ClientProperties(id controller, SEL selector, NSURL *url, NSInteger mode, NSInteger orientation, void *surface,
                                      NSInteger previewOrientation, NSString *identifier, BOOL saved, id result) {
    NSDictionary *properties = ((NSDictionary *(*)(id, SEL, id, NSInteger, NSInteger, void *, NSInteger, id, BOOL, id))originalClientProperties)(
        controller, selector, url, mode, orientation, surface, previewOrientation, identifier, saved, result);
    AVCapturePhoto *photo = [result valueForKey:@"capturePhoto"];
    if (properties.count || ![photo isKindOfClass:ATCapturePhoto.class]) return properties;
    NSMutableDictionary *filled = [NSMutableDictionary dictionary];
    void (^put)(const char *, id) = ^(const char *name, id value) {
        NSString *key = CameraUIKey(name);
        if (key && value) filled[key] = value;
    };
    // The preview and the full-size image turned by the photo's Exif orientation, as both lie as the sensor holds them.
    // CameraUI works the preview's orientation out with +[CAMOrientationUtilities imageOrientationOfResult:
    // withCaptureDevice:captureOrientation:], which in the Simulator returns 0, up, whatever the result, and the review
    // showed the photo on its side (picker-journey-41); the orientation it passes is left aside.
    static const UIImageOrientation turns[] = {UIImageOrientationUp, UIImageOrientationUp, UIImageOrientationUpMirrored, UIImageOrientationDown,
        UIImageOrientationDownMirrored, UIImageOrientationLeftMirrored, UIImageOrientationRight, UIImageOrientationRightMirrored, UIImageOrientationLeft};
    int exif = [photo.metadata[(id)kCGImagePropertyOrientation] intValue];
    UIImageOrientation turned = turns[exif >= 1 && exif <= 8 ? exif : 1];
    CGImageRef preview = photo.previewCGImageRepresentation;
    put("CAMCameraViewControllerPreviewImage", preview ? [UIImage imageWithCGImage:preview scale:1 orientation:turned] : nil);
    CGImageRef full = photo.CGImageRepresentation;
    put("CAMCameraViewControllerFullsizeImage", full ? [UIImage imageWithCGImage:full scale:1 orientation:turned] : nil);
    put("CAMCameraViewControllerFullsizeImageData", photo.fileDataRepresentation);
    put("CAMCameraViewControllerPhotoMetadata", [result valueForKey:@"metadata"]);
    put("CAMCameraViewControllerCaptureDate", [result valueForKey:@"captureDate"]);
    put("CAMCameraViewControllerPhotoURL", url);
    put("CAMCameraViewControllerCaptureMode", @(mode));
    put("CAMCameraViewControllerCaptureOrientation", @(orientation));
    put("CAMCameraViewControllerUniquePersistenceIdentifier", identifier);
    put("CAMCameraViewControllerSavedToPhotoLibrary", @(saved));
    return filled;
}

// -[CAMCameraViewController _clientPropertiesForVideoURL:…]: in the Simulator's CameraUI an empty dictionary, so the
// picker's review has no movie to show (CAMImagePickerCameraViewController makes its PLVideoView from the video URL) and
// "Use Video" none to give (PLNotifyImagePickerOfVideoAvailability is given that URL's file). Filled for a movie of the
// library's, under CameraUI's own keys, with the values CameraUI passes. The duration is left out: its key's type is not
// in the Simulator's code, and the picker reads the length from the file.
static IMP originalVideoClientProperties;
static BOOL RecordedHere(NSURL *url);

static NSDictionary *VideoClientProperties(id controller, SEL selector, NSURL *url, NSURL *rendered, CMTime duration, CGSize size, NSDate *created,
                                           NSInteger orientation, NSInteger previewOrientation, id adjustments, NSString *identifier, BOOL saved) {
    NSDictionary *properties = ((NSDictionary *(*)(id, SEL, NSURL *, NSURL *, CMTime, CGSize, NSDate *, NSInteger, NSInteger, id, NSString *, BOOL))
                                    originalVideoClientProperties)(controller, selector, url, rendered, duration, size, created, orientation,
                                                                   previewOrientation, adjustments, identifier, saved);
    if (properties.count || !RecordedHere(url)) return properties;
    NSMutableDictionary *filled = [NSMutableDictionary dictionary];
    void (^put)(const char *, id) = ^(const char *name, id value) {
        NSString *key = CameraUIKey(name);
        if (key && value) filled[key] = value;
    };
    put("CAMCameraViewControllerVideoURL", url);
    put("CAMCameraViewControllerCaptureDate", created);
    put("CAMCameraViewControllerCaptureOrientation", @(orientation));
    put("CAMCameraViewControllerUniquePersistenceIdentifier", identifier);
    put("CAMCameraViewControllerSavedToPhotoLibrary", @(saved));
    if (adjustments) filled[@"CAMCameraViewControllerAdjustments"] = adjustments;     // a literal in CameraUI, not exported
    Say(@"CameraUI's properties of the movie %@ filled in: %.1f s, %.0f x %.0f", url.lastPathComponent, CMTimeGetSeconds(duration), size.width, size.height);
    return filled;
}

// What UIKit's camera picker asks of the device, answered as a phone with these cameras answers it. In the Simulator's
// UIKit `isCameraDeviceAvailable:` is NO whatever the device, and movies from the camera wait for MobileGestalt's
// video-camera, which the Simulator's device profile answers no where it answers yes to still-camera.
static IMP originalCameraDeviceAvailable, originalMediaTypeAvailable;

static BOOL CameraDeviceAvailable(Class class, SEL selector, UIImagePickerControllerCameraDevice camera) {
    if (camera == UIImagePickerControllerCameraDeviceRear) return Back != nil;
    if (camera == UIImagePickerControllerCameraDeviceFront) return Front != nil;
    return ((BOOL (*)(Class, SEL, UIImagePickerControllerCameraDevice))originalCameraDeviceAvailable)(class, selector, camera);
}

static BOOL MediaTypeAvailable(Class class, SEL selector, NSString *type, UIImagePickerControllerSourceType source) {
    if (source == UIImagePickerControllerSourceTypeCamera && [type isEqualToString:@"public.movie"] && Back) return YES;
    return ((BOOL (*)(Class, SEL, NSString *, UIImagePickerControllerSourceType))originalMediaTypeAvailable)(class, selector, type, source);
}

static void SwitchOnCameraUI(void) {
    static BOOL done;
    if (done) return;
    Class engine = objc_getClass("CAMCaptureEngine");
    if (!engine) return;
    @synchronized (engine) {
        if (done) return;
        done = YES;
        SEL finished = @selector(captureOutput:didFinishProcessingPhoto:error:);
        if (![engine instancesRespondToSelector:finished]) class_addMethod(engine, finished, (IMP)EngineFinishedPhoto, "v@:@@@");
        originalExecuteCommand = Replace(engine, NSSelectorFromString(@"_executeCommand:withContext:"), (IMP)ExecuteCommand);
        originalEngineStart = Replace(engine, NSSelectorFromString(@"_sessionQueue_startWithRetryCount:retryInterval:logReason:completion:"), (IMP)EngineStart);
        originalEngineStop = Replace(engine, NSSelectorFromString(@"stopWithCompletion:"), (IMP)EngineStop);
        Class preview = objc_getClass("CAMPreviewView");
        if (preview) originalPreviewSetLayer = Replace(preview, NSSelectorFromString(@"setVideoPreviewLayer:"), (IMP)PreviewSetLayer);
        Class camera = objc_getClass("CAMCameraViewController");
        SEL properties = NSSelectorFromString(@"_clientPropertiesForStillImageWithURL:captureMode:captureOrientation:previewSurface:previewOrientation:"
                                              @"uniqueIdentifier:savedToPhotoLibrary:captureResult:");
        if (camera) originalClientProperties = Replace(camera, properties, (IMP)ClientProperties);
        SEL videoProperties = NSSelectorFromString(@"_clientPropertiesForVideoURL:renderedURL:duration:size:creationDate:captureOrientation:"
                                                   @"previewOrientation:adjustments:uniqueIdentifier:savedToPhotoLibrary:");
        if ([camera instancesRespondToSelector:videoProperties]) originalVideoClientProperties = Replace(camera, videoProperties, (IMP)VideoClientProperties);
        if (originalExecuteCommand && originalEngineStart && originalEngineStop) Say(@"CameraUI's capture engine runs its commands");
    }
}

static id SessionInit(AVCaptureSession *session, SEL selector) {
    SwitchOnCameraUI();
    return ((id (*)(id, SEL))originalSessionInit)(session, selector);
}

// AVCaptureConnection: those that an app makes itself from the ports of attrapp's camera and microphone, as it does in
// a multi-camera session, and adds to the session. AVFoundation's -initWithInputPorts:output: and
// -initWithInputPort:videoPreviewLayer: only keep what they are given (camera-views-154); here they make the
// library's connection, which the session then ties to the output or the layer.

static IMP originalConnectionInitPorts, originalConnectionInitLayer, originalConnectionWithPorts, originalConnectionWithLayer,
    originalCanAddConnection, originalAddConnection, originalRemoveConnection;

static BOOL PortIsTheLibrarys(AVCaptureInputPort *port) {
    AVCaptureInput *input = port.input;
    return [input isKindOfClass:ATCameraInput.class] || [input isKindOfClass:ATMicrophoneInput.class];
}

typedef id (*ConnectionInitializer)(id NS_RELEASES_ARGUMENT, SEL, id, id) NS_RETURNS_RETAINED;
static id ConnectionInitWithPorts(id NS_RELEASES_ARGUMENT connection, SEL selector, NSArray<AVCaptureInputPort *> *ports, AVCaptureOutput *output) NS_RETURNS_RETAINED;
static id ConnectionInitWithPorts(id NS_RELEASES_ARGUMENT connection, SEL selector, NSArray<AVCaptureInputPort *> *ports, AVCaptureOutput *output) {
    if (!output || !PortIsTheLibrarys(ports.firstObject)) return ((ConnectionInitializer)originalConnectionInitPorts)(connection, selector, ports, output);
    (void)CFBridgingRetain(connection);              // AVFoundation's connection, never initialized: kept, not deallocated half made
    return [ATCameraConnection fromPorts:ports output:output layer:nil];
}

static id ConnectionInitWithLayer(id NS_RELEASES_ARGUMENT connection, SEL selector, AVCaptureInputPort *port, AVCaptureVideoPreviewLayer *layer) NS_RETURNS_RETAINED;
static id ConnectionInitWithLayer(id NS_RELEASES_ARGUMENT connection, SEL selector, AVCaptureInputPort *port, AVCaptureVideoPreviewLayer *layer) {
    if (!layer || !PortIsTheLibrarys(port) || ![port.mediaType isEqual:AVMediaTypeVideo])
        return ((ConnectionInitializer)originalConnectionInitLayer)(connection, selector, port, layer);
    (void)CFBridgingRetain(connection);
    return [ATCameraConnection fromPorts:@[port] output:nil layer:layer];
}

static id ConnectionWithPorts(Class class, SEL selector, NSArray<AVCaptureInputPort *> *ports, AVCaptureOutput *output) {
    if (output && PortIsTheLibrarys(ports.firstObject)) return [ATCameraConnection fromPorts:ports output:output layer:nil];
    return ((id (*)(Class, SEL, id, id))originalConnectionWithPorts)(class, selector, ports, output);
}

static id ConnectionWithLayer(Class class, SEL selector, AVCaptureInputPort *port, AVCaptureVideoPreviewLayer *layer) {
    if (layer && PortIsTheLibrarys(port) && [port.mediaType isEqual:AVMediaTypeVideo]) return [ATCameraConnection fromPorts:@[port] output:nil layer:layer];
    return ((id (*)(Class, SEL, id, id))originalConnectionWithLayer)(class, selector, port, layer);
}

// Why a connection of the library's may not be added to a session; nil where it may. As AVFoundation's rules have it:
// its input and its output in the session, a port of the media type that the output takes, and one connection of each
// kind to an output or a layer.
static NSString *ConnectionProblem(AVCaptureSession *session, ATCameraConnection *connection) {
    AVCaptureInputPort *port = connection.inputPorts.firstObject;
    if (![session.inputs containsObject:port.input]) return @"its input is not in the session";
    AVCaptureOutput *output = connection.output;
    AVCaptureVideoPreviewLayer *layer = connection.videoPreviewLayer;
    if (output) {
        if (![session.outputs containsObject:output]) return @"its output is not in the session";
        BOOL metadata = [output isKindOfClass:AVCaptureMetadataOutput.class];
        if (connection.carriesSound ? !TakesSound(output)
                                    : [output isKindOfClass:AVCaptureAudioDataOutput.class] ||
                                      ![port.mediaType isEqual:metadata ? AVMediaTypeMetadataObject : AVMediaTypeVideo])
            return [NSString stringWithFormat:@"%@ does not take a port of %@", output.class, port.mediaType];
        ATSession *state = LibrarySessionOfOutput(output);
        BOOL connected = connection.carriesSound ? SoundConnectionIfAny(output, state ?: StateOf(session)) != nil
                                                 : state.input && ConnectionOfOutput(output, state);
        if (connected) return @"its output has a connection of that kind already";
    } else if (layer) {
        if (objc_getAssociatedObject(layer, &ConnectionKey)) return @"its preview layer has a connection already";
        if (((ATSession *)Recall(layer, &LayerKey)).session != session) return @"its preview layer is not of the session";
    } else {
        return @"it has neither an output nor a preview layer";
    }
    return nil;
}

static BOOL CanAddConnection(AVCaptureSession *session, SEL selector, AVCaptureConnection *connection) {
    if (![connection isKindOfClass:ATCameraConnection.class]) return ((BOOL (*)(id, SEL, id))originalCanAddConnection)(session, selector, connection);
    NSString *problem = ConnectionProblem(session, (ATCameraConnection *)connection);
    if (problem) Say(@"a connection may not be added: %@", problem);
    return problem == nil;
}

// A connection that the app adds: its output or its layer gets the pictures of the camera whose port it has, from
// that camera's share in a multi-camera session, or the microphone's sound.
static void AddConnection(AVCaptureSession *session, SEL selector, AVCaptureConnection *connection) {
    if (![connection isKindOfClass:ATCameraConnection.class]) {
        ((void (*)(id, SEL, id))originalAddConnection)(session, selector, connection);
        return;
    }
    ATCameraConnection *added = (ATCameraConnection *)connection;
    NSString *problem = ConnectionProblem(session, added);
    if (problem) [NSException raise:NSInvalidArgumentException format:@"*** -[AVCaptureSession addConnection:] Cannot add a connection: %@", problem];
    ATSession *state = StateOf(session);
    AVCaptureInput *input = added.inputPorts.firstObject.input;
    ATSession *owner = ShareOfInput(state, input) ?: state;
    AVCaptureOutput *output = added.output;
    AVCaptureVideoPreviewLayer *layer = added.videoPreviewLayer;
    if (output && added.carriesSound) {
        objc_setAssociatedObject(output, &SoundConnectionKey, added, OBJC_ASSOCIATION_RETAIN);
        if (!CameraSessionOfOutput(output)) Remember(output, &OutputKey, state);
    } else if (output) {
        objc_setAssociatedObject(output, &ConnectionKey, added, OBJC_ASSOCIATION_RETAIN);
        Remember(output, &OutputKey, owner);
        if (owner.running) Send(owner, @{@"codes": CodesWanted(owner)});
    } else {
        objc_setAssociatedObject(layer, &ConnectionKey, added, OBJC_ASSOCIATION_RETAIN);
        ATSession *before = Recall(layer, &LayerKey);
        if (before != owner) {
            [before.layers removeObject:layer];
            [owner.layers addObject:layer];
            Remember(layer, &LayerKey, owner);
        }
        if (owner.latest) Show(owner, owner.latest);
    }
    Say(@"the app connected the %@ to %@", added.carriesSound ? @"microphone" : CameraOf(owner).localizedName ?: @"camera",
        output ? NSStringFromClass(output.class) : @"a preview layer");
}

// A connection taken away: its output or layer has only the connections that the app adds from then on.
static void RemoveConnection(AVCaptureSession *session, SEL selector, AVCaptureConnection *connection) {
    if (![connection isKindOfClass:ATCameraConnection.class]) {
        ((void (*)(id, SEL, id))originalRemoveConnection)(session, selector, connection);
        return;
    }
    ATCameraConnection *removed = (ATCameraConnection *)connection;
    ATSession *state = StateOf(session);
    id owner = removed.output ?: removed.videoPreviewLayer;
    const void *key = removed.carriesSound ? &SoundConnectionKey : &ConnectionKey;
    if (!owner || objc_getAssociatedObject(owner, key) != removed) return;
    objc_setAssociatedObject(owner, key, nil, OBJC_ASSOCIATION_RETAIN);
    objc_setAssociatedObject(owner, &ExplicitKey, @YES, OBJC_ASSOCIATION_RETAIN);
    if (removed.output && !removed.carriesSound) Remember(removed.output, &OutputKey, state);
    if (removed.videoPreviewLayer) {
        AVCaptureVideoPreviewLayer *layer = removed.videoPreviewLayer;
        ATSession *before = Recall(layer, &LayerKey);
        if (before != state) {
            [before.layers removeObject:layer];
            [state.layers addObject:layer];
            Remember(layer, &LayerKey, state);
        }
        dispatch_async(dispatch_get_main_queue(), ^{ PictureLayerOf(layer).contents = nil; });
    }
}

// The cameras that a discovery session's devices can run together in a multi-camera session: the back and the front,
// where it found both, as the sets a phone gives of its wide cameras. AVFoundation's own asks each device found what
// only its own devices answer (-_isBravoVariant, which ended Scanner in camera-tests-22), so it is asked only where
// none of attrapp's devices were found.
static IMP originalSupportedSets;

static NSArray<NSSet<AVCaptureDevice *> *> *SupportedSets(AVCaptureDeviceDiscoverySession *discovery, SEL selector) {
    NSArray<AVCaptureDevice *> *devices = discovery.devices;
    BOOL found = [devices indexOfObjectPassingTest:^BOOL(AVCaptureDevice *device, NSUInteger index, BOOL *stop) {
        return [device isKindOfClass:ATCameraDevice.class] || [device isKindOfClass:ATMicrophone.class];
    }] != NSNotFound;
    if (!found) return ((NSArray *(*)(id, SEL))originalSupportedSets)(discovery, selector);
    return [devices containsObject:Back] && [devices containsObject:Front] ? @[[NSSet setWithObjects:Back, Front, nil]] : @[];
}

// AVCaptureOutput and its kinds.

static IMP originalConnections, originalConnectionWithType, originalSetVideoSettings, originalVideoSettings, originalPixelFormats,
    originalAvailableTypes, originalSetTypes, originalTypes, originalCapture, originalCodecs, originalFileTypes, originalFlashModes;

// An output's connections: the camera's for all but an audio data output, and the microphone's for that one and a movie
// file output, where the session has each; or those the app added, for an output added with none.
static NSArray<AVCaptureConnection *> *Connections(AVCaptureOutput *output, SEL selector) {
    ATSession *state = LibrarySessionOfOutput(output);
    if (!state) return ((NSArray *(*)(id, SEL))originalConnections)(output, selector);
    NSMutableArray<AVCaptureConnection *> *connections = [NSMutableArray array];
    ATCameraConnection *pictures = state.input && ![output isKindOfClass:AVCaptureAudioDataOutput.class] ? ConnectionOfOutput(output, state) : nil;
    ATCameraConnection *sound = SoundConnectionIfAny(output, state);
    if (pictures) [connections addObject:pictures];
    if (sound) [connections addObject:sound];
    return connections;
}

static AVCaptureConnection *ConnectionWithType(AVCaptureOutput *output, SEL selector, AVMediaType type) {
    ATSession *state = LibrarySessionOfOutput(output);
    if (!state) return ((AVCaptureConnection *(*)(id, SEL, AVMediaType))originalConnectionWithType)(output, selector, type);
    if (state.input && ![output isKindOfClass:AVCaptureAudioDataOutput.class] &&
        ([type isEqualToString:AVMediaTypeVideo] || [type isEqualToString:AVMediaTypeMetadataObject])) return ConnectionOfOutput(output, state);
    return [type isEqualToString:AVMediaTypeAudio] ? SoundConnectionIfAny(output, state) : nil;
}

// What AVFoundation recommends to an app that writes its own movies from a video or an audio data output, as the movie
// file output would record them: the camera's frames as delivered, in its first codec, and the microphone's AAC.
static IMP originalRecommendedVideo, originalRecommendedVideoForCodec, originalWriterCodecs, originalRecommendedSound;

static NSArray<AVVideoCodecType> *MovieCodecs(void);
static NSDictionary *DeliveredSettings(AVCaptureVideoDataOutput *output, ATSession *state);

static NSDictionary *RecommendedVideoFor(AVCaptureVideoDataOutput *output, ATSession *state, AVVideoCodecType codec) {
    if (![MovieCodecs() containsObject:codec]) return nil;
    NSDictionary *delivered = DeliveredSettings(output, state);
    return @{AVVideoCodecKey: codec, AVVideoWidthKey: delivered[(id)kCVPixelBufferWidthKey], AVVideoHeightKey: delivered[(id)kCVPixelBufferHeightKey]};
}

static NSDictionary *RecommendedVideo(AVCaptureVideoDataOutput *output, SEL selector, AVFileType type) {
    ATSession *state = CameraSessionOfOutput(output);
    if (!state) return ((NSDictionary *(*)(id, SEL, id))originalRecommendedVideo)(output, selector, type);
    return RecommendedVideoFor(output, state, MovieCodecs().firstObject);
}

static NSDictionary *RecommendedVideoForCodec(AVCaptureVideoDataOutput *output, SEL selector, AVVideoCodecType codec, AVFileType type) {
    ATSession *state = CameraSessionOfOutput(output);
    if (!state) return ((NSDictionary *(*)(id, SEL, id, id))originalRecommendedVideoForCodec)(output, selector, codec, type);
    return RecommendedVideoFor(output, state, codec);
}

static NSArray<AVVideoCodecType> *WriterCodecs(AVCaptureVideoDataOutput *output, SEL selector, AVFileType type) {
    if (CameraSessionOfOutput(output)) return MovieCodecs();
    return ((NSArray *(*)(id, SEL, id))originalWriterCodecs)(output, selector, type);
}

static NSDictionary *RecommendedSound(AVCaptureAudioDataOutput *output, SEL selector, AVFileType type) {
    if (LibrarySessionOfOutput(output).microphone) return SoundSettings();
    return ((NSDictionary *(*)(id, SEL, id))originalRecommendedSound)(output, selector, type);
}

static void SetVideoSettings(AVCaptureVideoDataOutput *output, SEL selector, NSDictionary *settings) {
    @try {
        ((void (*)(id, SEL, id))originalSetVideoSettings)(output, selector, settings);
    } @catch (NSException *exception) {
        Say(@"AVFoundation would not take the video settings (%@); the library keeps them", exception.reason);
    }
    objc_setAssociatedObject(output, &SettingsKey, settings, OBJC_ASSOCIATION_COPY);
}

// What a video data output says of its frames on a phone is the settings the app gave with the size of the frames it
// delivers, turned as its connection turns them; VisionKit's scanner maps what it finds onto its preview from that size
// (camera-views-93). An output in a session with attrapp's camera says the same.
static NSDictionary *DeliveredSettings(AVCaptureVideoDataOutput *output, ATSession *state) {
    NSMutableDictionary *settings = [objc_getAssociatedObject(output, &SettingsKey) mutableCopy] ?: [NSMutableDictionary dictionary];
    if (!settings[(id)kCVPixelBufferPixelFormatTypeKey]) settings[(id)kCVPixelBufferPixelFormatTypeKey] = @(kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange);
    if (!settings[(id)kCVPixelBufferWidthKey] || !settings[(id)kCVPixelBufferHeightKey]) {
        CMVideoDimensions sensor = SensorSizeOf(state);
        BOOL turned = fmod(ConnectionOfOutput(output, state).videoRotationAngle, 180) != 0;
        settings[(id)kCVPixelBufferWidthKey] = @(turned ? sensor.height : sensor.width);
        settings[(id)kCVPixelBufferHeightKey] = @(turned ? sensor.width : sensor.height);
    }
    return settings;
}

static NSDictionary *VideoSettings(AVCaptureVideoDataOutput *output, SEL selector) {
    ATSession *state = CameraSessionOfOutput(output);
    if (state) return DeliveredSettings(output, state);
    NSDictionary *kept = objc_getAssociatedObject(output, &SettingsKey);
    if (kept) return kept;
    @try {
        return ((NSDictionary *(*)(id, SEL))originalVideoSettings)(output, selector);
    } @catch (NSException *exception) {
        return @{(id)kCVPixelBufferPixelFormatTypeKey: @(kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange)};
    }
}

// A video data output can be asked for the scene's stability with each frame (setSceneStabilityMetadataEnabled:, which
// VisionKit's scanner uses), and a phone's capture pipeline then attaches SceneStabilityMetric to the frames, from 0 to
// 1, the most stable. AVFoundation answers whether it can from its own capture session, which has no camera, and
// VisionKit asks before its output is in a session. With the library in the app every video data output can, as its
// cameras are the app's cameras; as they are held still, each frame says 1.
static BOOL StabilitySupported(AVCaptureVideoDataOutput *output, SEL selector) {
    return YES;
}

static BOOL StabilityEnabled(AVCaptureVideoDataOutput *output, SEL selector) {
    return [objc_getAssociatedObject(output, &StabilityKey) boolValue];
}

static void SetStabilityEnabled(AVCaptureVideoDataOutput *output, SEL selector, BOOL enabled) {
    objc_setAssociatedObject(output, &StabilityKey, @(enabled), OBJC_ASSOCIATION_RETAIN);
    Say(@"the app %@ the scene's stability with each frame", enabled ? @"asks for" : @"no longer asks for");
}

static NSArray<NSNumber *> *PixelFormats(AVCaptureVideoDataOutput *output, SEL selector) {
    if (CameraSessionOfOutput(output))
        return @[@(kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange), @(kCVPixelFormatType_420YpCbCr8BiPlanarFullRange), @(kCVPixelFormatType_32BGRA)];
    return ((NSArray *(*)(id, SEL))originalPixelFormats)(output, selector);
}

static NSArray<AVMetadataObjectType> *AvailableTypes(AVCaptureMetadataOutput *output, SEL selector) {
    if (CameraSessionOfOutput(output)) return MetadataTypes();
    return ((NSArray *(*)(id, SEL))originalAvailableTypes)(output, selector);
}

static void SetTypes(AVCaptureMetadataOutput *output, SEL selector, NSArray<AVMetadataObjectType> *types) {
    ATSession *state = CameraSessionOfOutput(output);
    if (!state) {
        ((void (*)(id, SEL, id))originalSetTypes)(output, selector, types);
        return;
    }
    for (AVMetadataObjectType type in types)
        if (![MetadataTypes() containsObject:type])
            [NSException raise:NSInvalidArgumentException format:@"*** -[AVCaptureMetadataOutput setMetadataObjectTypes:] Unsupported type found - use -availableMetadataObjectTypes"];
    objc_setAssociatedObject(output, &TypesKey, [types copy] ?: @[], OBJC_ASSOCIATION_RETAIN);
    Say(@"the app reads %@", [types componentsJoinedByString:@", "]);
    if (state.running) Send(state, @{@"codes": CodesWanted(state)});
}

static NSArray<AVMetadataObjectType> *Types(AVCaptureMetadataOutput *output, SEL selector) {
    return TypesOf(output) ?: ((NSArray *(*)(id, SEL))originalTypes)(output, selector);
}

// The photo's file as the settings ask for it, as a phone's photo output writes it: HEIC where they ask for HEVC, and
// JPEG otherwise, which settings made with nothing asked for ask for (AVCapturePhotoSettings' own default,
// camera-views-129).
static BOOL AsksForHEIC(AVCapturePhotoSettings *settings) {
    return [settings.format[AVVideoCodecKey] isEqual:AVVideoCodecTypeHEVC] || [settings.processedFileType isEqual:AVFileTypeHEIC];
}

// A Live Photo's photo carries the content identifier that pairs it with its movie in Apple's maker note, under 17
// (AVCapturePhotoOutput.h: "a similar identifier in the MakerNote of the photo complement").
// The photo as a file: HEIC or JPEG as the settings ask, and TIFF for an uncompressed format, whose pixels the photo
// gives as they are (pixelBuffer); its pixels as the sensor holds them, with the Exif orientation that turns them.
// The phone's name as MobileGestalt gives it ("marketing-name", which in a Simulator comes from the device type's
// capabilities: "iPhone 18 Pro"), and its system's version, as a phone's camera writes them into a photo.
static NSString *PhoneName(void) {
    static NSString *name;
    static dispatch_once_t once;
    dispatch_once(&once, ^{
        CFTypeRef (*copyAnswer)(CFStringRef) = (CFTypeRef (*)(CFStringRef))dlsym(RTLD_DEFAULT, "MGCopyAnswer");
        if (!copyAnswer) {
            void *gestalt = dlopen("/usr/lib/libMobileGestalt.dylib", RTLD_LAZY);
            if (gestalt) copyAnswer = (CFTypeRef (*)(CFStringRef))dlsym(gestalt, "MGCopyAnswer");
        }
        id answer = copyAnswer ? CFBridgingRelease(copyAnswer(CFSTR("marketing-name"))) : nil;
        name = [answer isKindOfClass:NSString.class] && [answer length] ? answer : @"iPhone";
    });
    return name;
}

static NSString *SystemVersion(void) {
    NSOperatingSystemVersion version = NSProcessInfo.processInfo.operatingSystemVersion;
    return version.patchVersion ? [NSString stringWithFormat:@"%ld.%ld.%ld", (long)version.majorVersion, (long)version.minorVersion, (long)version.patchVersion]
                                : [NSString stringWithFormat:@"%ld.%ld", (long)version.majorVersion, (long)version.minorVersion];
}

// What a phone's camera writes into a photo besides its pixels, in AVCapturePhoto's metadata and in its file: the
// orientation; in Exif when it was taken, in the device's zone, its size and the exposure the camera answers for its
// frames (ExifOf); in TIFF the phone's make, name and system and the time again. A Live Photo's photo carries the
// identifier that pairs it with its movie in Apple's maker note.
static NSDictionary *PhotoMetadataOf(CGImageRef image, int orientation, ATCameraDevice *camera, NSDate *taken, NSString *identifier) {
    if (!image) return @{};
    NSDateFormatter *format = [NSDateFormatter new];
    format.locale = [NSLocale localeWithLocaleIdentifier:@"en_US_POSIX"];
    format.timeZone = NSTimeZone.localTimeZone;
    format.dateFormat = @"yyyy:MM:dd HH:mm:ss";
    NSString *when = [format stringFromDate:taken];
    NSInteger offset = [NSTimeZone.localTimeZone secondsFromGMTForDate:taken] / 60;
    NSString *zone = [NSString stringWithFormat:@"%@%02ld:%02ld", offset < 0 ? @"-" : @"+", labs(offset) / 60, labs(offset) % 60];
    NSString *subsecond = [NSString stringWithFormat:@"%03d", (int)(fmod(taken.timeIntervalSince1970, 1) * 1000)];
    NSMutableDictionary *exif = [ExifOf(camera) mutableCopy];
    [exif addEntriesFromDictionary:@{(id)kCGImagePropertyExifDateTimeOriginal: when, (id)kCGImagePropertyExifDateTimeDigitized: when,
        (id)kCGImagePropertyExifSubsecTimeOriginal: subsecond, (id)kCGImagePropertyExifSubsecTimeDigitized: subsecond,
        (id)kCGImagePropertyExifOffsetTime: zone, (id)kCGImagePropertyExifOffsetTimeOriginal: zone, (id)kCGImagePropertyExifOffsetTimeDigitized: zone,
        (id)kCGImagePropertyExifPixelXDimension: @(CGImageGetWidth(image)), (id)kCGImagePropertyExifPixelYDimension: @(CGImageGetHeight(image)),
        (id)kCGImagePropertyExifLensMake: @"Apple"}];
    NSDictionary *tiff = @{(id)kCGImagePropertyTIFFMake: @"Apple", (id)kCGImagePropertyTIFFModel: PhoneName(),
        (id)kCGImagePropertyTIFFHostComputer: PhoneName(), (id)kCGImagePropertyTIFFSoftware: SystemVersion(),
        (id)kCGImagePropertyTIFFDateTime: when, (id)kCGImagePropertyTIFFOrientation: @(orientation)};
    NSMutableDictionary *metadata = [@{(id)kCGImagePropertyOrientation: @(orientation), (id)kCGImagePropertyPixelWidth: @(CGImageGetWidth(image)),
        (id)kCGImagePropertyPixelHeight: @(CGImageGetHeight(image)), (id)kCGImagePropertyDPIWidth: @72, (id)kCGImagePropertyDPIHeight: @72,
        (id)kCGImagePropertyExifDictionary: exif, (id)kCGImagePropertyTIFFDictionary: tiff} mutableCopy];
    if (identifier) metadata[(id)kCGImagePropertyMakerAppleDictionary] = @{@"17": identifier};
    return metadata;
}

static NSData *PhotoDataOf(CGImageRef image, NSDictionary *metadata, AVCapturePhotoSettings *settings) {
    NSMutableData *data = [NSMutableData data];
    CFStringRef type = settings.format[(id)kCVPixelBufferPixelFormatTypeKey] ? CFSTR("public.tiff") : AsksForHEIC(settings) ? CFSTR("public.heic") : CFSTR("public.jpeg");
    CGImageDestinationRef destination = CGImageDestinationCreateWithData((__bridge CFMutableDataRef)data, type, 1, NULL);
    if (!destination) return nil;
    NSMutableDictionary *properties = [metadata mutableCopy];
    properties[(id)kCGImageDestinationLossyCompressionQuality] = @0.9;
    CGImageDestinationAddImage(destination, image, (__bridge CFDictionaryRef)properties);
    BOOL done = CGImageDestinationFinalize(destination);
    CFRelease(destination);
    return done ? data : nil;
}

static CGAffineTransform TrackTransform(CGFloat angle, int32_t width, int32_t height);

// The identifier that pairs a Live Photo's photo with its movie: AVFoundation's settings make one of their own for each
// capture (AVCapturePhotoOutput.h: "AVCapturePhotoSettings generates a unique content identifier for you"), read from
// them where they have it.
static NSString *ContentIdentifierOf(AVCapturePhotoSettings *settings) {
    SEL selector = NSSelectorFromString(@"livePhotoContentIdentifier");
    id identifier = nil;
    if ([settings respondsToSelector:selector]) {
        @try { identifier = ((id (*)(id, SEL))objc_msgSend)(settings, selector); } @catch (NSException *exception) {}
    }
    if ([identifier isKindOfClass:NSUUID.class]) identifier = [identifier UUIDString];
    if ([identifier isKindOfClass:NSString.class] && [identifier length]) return identifier;
    Say(@"AVFoundation's settings gave no content identifier (%@); the library makes one", identifier);
    return NSUUID.UUID.UUIDString;
}

static BOOL WaitUntilReady(AVAssetWriterInput *input) {
    for (int tries = 0; !input.readyForMoreMediaData && tries < 1000; tries++) usleep(5000);
    return input.readyForMoreMediaData;
}

// A Live Photo's movie as a phone's photo output writes it (AVCapturePhotoOutput.h): a QuickTime movie of the pictures
// gathered, lying as the sensor does with the photo connection's turn as its transform, with the sound where the
// session has the microphone, the content identifier that pairs it with its photo and the app's own metadata, and
// the photo's time in a timed metadata track (com.apple.quicktime.still-image-time). Its length and the photo's time
// in it go to DURATION and DISPLAY.
static NSError *WriteLiveMovie(ATLiveMovie *movie, NSURL *url, AVCapturePhotoSettings *settings, ATSession *state, ATCameraConnection *connection,
                               NSString *identifier, CMTime *duration, CMTime *display) {
    NSArray<NSArray *> *pictures = movie.pictures;
    if (!pictures.count) return RecordingError(AVErrorNoDataCaptured, NO, @"no picture came for the Live Photo's movie");
    CMVideoDimensions size = SensorSizeOf(state);
    NSError *error = nil;
    AVAssetWriter *writer = [AVAssetWriter assetWriterWithURL:url fileType:AVFileTypeQuickTimeMovie error:&error];
    if (!writer) return error ?: RecordingError(AVErrorUnknown, NO, @"the Live Photo's movie could not be written");
    NSArray<AVVideoCodecType> *codecs = MovieCodecs();
    AVVideoCodecType codec = [codecs containsObject:settings.livePhotoVideoCodecType] ? settings.livePhotoVideoCodecType
                                                                                      : ([codecs containsObject:AVVideoCodecTypeH264] ? AVVideoCodecTypeH264 : codecs.firstObject);
    if (!codec) return RecordingError(AVErrorUnknown, NO, @"the device has no video encoder for the Live Photo's movie");
    AVAssetWriterInput *video = [AVAssetWriterInput assetWriterInputWithMediaType:AVMediaTypeVideo
                                                                   outputSettings:@{AVVideoCodecKey: codec, AVVideoWidthKey: @(size.width), AVVideoHeightKey: @(size.height)}];
    video.expectsMediaDataInRealTime = YES;
    video.transform = TrackTransform(connection.videoRotationAngle, size.width, size.height);
    NSDictionary *pixels = @{(id)kCVPixelBufferPixelFormatTypeKey: @(kCVPixelFormatType_32BGRA), (id)kCVPixelBufferWidthKey: @(size.width),
                             (id)kCVPixelBufferHeightKey: @(size.height)};
    AVAssetWriterInputPixelBufferAdaptor *adaptor = [AVAssetWriterInputPixelBufferAdaptor assetWriterInputPixelBufferAdaptorWithAssetWriterInput:video
                                                                                                                      sourcePixelBufferAttributes:pixels];
    AVAssetWriterInput *sound = nil;
    if (movie.sounds.count) {
        sound = [AVAssetWriterInput assetWriterInputWithMediaType:AVMediaTypeAudio outputSettings:SoundSettings() sourceFormatHint:HeardDescription()];
        sound.expectsMediaDataInRealTime = YES;
    }
    CMFormatDescriptionRef stillFormat = NULL;
    NSArray *specifications = @[@{(id)kCMMetadataFormatDescriptionMetadataSpecificationKey_Identifier: @"mdta/com.apple.quicktime.still-image-time",
                                  (id)kCMMetadataFormatDescriptionMetadataSpecificationKey_DataType: (__bridge id)kCMMetadataBaseDataType_SInt8}];
    CMMetadataFormatDescriptionCreateWithMetadataSpecifications(NULL, kCMMetadataFormatType_Boxed, (__bridge CFArrayRef)specifications, &stillFormat);
    AVAssetWriterInput *still = stillFormat ? [AVAssetWriterInput assetWriterInputWithMediaType:AVMediaTypeMetadata outputSettings:nil sourceFormatHint:stillFormat] : nil;
    if (stillFormat) CFRelease(stillFormat);
    AVAssetWriterInputMetadataAdaptor *stills = still ? [AVAssetWriterInputMetadataAdaptor assetWriterInputMetadataAdaptorWithAssetWriterInput:still] : nil;
    NSMutableArray<AVAssetWriterInput *> *inputs = [NSMutableArray arrayWithObject:video];
    if (sound) [inputs addObject:sound];
    if (still) [inputs addObject:still];
    for (AVAssetWriterInput *input in inputs) {
        if (![writer canAddInput:input]) return RecordingError(AVErrorUnknown, NO, @"the Live Photo's movie could not take its tracks");
        [writer addInput:input];
    }
    AVMutableMetadataItem *pairing = [AVMutableMetadataItem metadataItem];
    pairing.keySpace = AVMetadataKeySpaceQuickTimeMetadata;
    pairing.key = AVMetadataQuickTimeMetadataKeyContentIdentifier;
    pairing.value = identifier;
    pairing.dataType = (__bridge NSString *)kCMMetadataBaseDataType_UTF8;
    writer.metadata = [@[pairing] arrayByAddingObjectsFromArray:settings.livePhotoMovieMetadata ?: @[]];
    if (![writer startWriting]) return writer.error ?: RecordingError(AVErrorUnknown, NO, @"the Live Photo's movie could not be begun");
    CMTime first = LiveTimeOf(pictures.firstObject), last = LiveTimeOf(pictures.lastObject);
    CMTime frame = CameraOf(state).activeVideoMinFrameDuration;
    if (!CMTIME_IS_NUMERIC(frame) || CMTimeCompare(frame, kCMTimeZero) <= 0) frame = CMTimeMake(1, 15);
    CMTime shown = CMTimeMaximum(first, CMTimeMinimum(movie.photo, last));
    [writer startSessionAtSourceTime:first];
    // The photo's time first, and that track done, so that the writer does not wait for it among the pictures.
    if (stills) {
        AVMutableMetadataItem *item = [AVMutableMetadataItem metadataItem];
        item.keySpace = AVMetadataKeySpaceQuickTimeMetadata;
        item.key = @"com.apple.quicktime.still-image-time";
        item.value = @0;
        item.dataType = (__bridge NSString *)kCMMetadataBaseDataType_SInt8;
        if (WaitUntilReady(still)) [stills appendTimedMetadataGroup:[[AVTimedMetadataGroup alloc] initWithItems:@[item] timeRange:CMTimeRangeMake(shown, frame)]];
        [still markAsFinished];
    }
    // Pictures and sound in the order of their times, sound from the first picture on.
    NSMutableArray *all = [NSMutableArray arrayWithArray:pictures];
    for (id sample in movie.sounds)
        if (CMTimeCompare(LiveTimeOf(sample), first) >= 0) [all addObject:sample];
    [all sortWithOptions:NSSortStable usingComparator:^NSComparisonResult(id one, id other) { return (NSComparisonResult)CMTimeCompare(LiveTimeOf(one), LiveTimeOf(other)); }];
    for (id kept in all) {
        BOOL written = NO;
        if ([kept isKindOfClass:NSArray.class]) {
            CGImageRef decoded = Decode(((NSArray *)kept)[1]);
            CGImageRef upright = decoded ? Zoomed(decoded, [((NSArray *)kept)[2] doubleValue]) : NULL;
            CGImageRelease(decoded);
            CVPixelBufferRef buffer = upright ? TurnedPixels(upright, 0, connection.isVideoMirrored, size.width, size.height) : NULL;
            CGImageRelease(upright);
            written = buffer && WaitUntilReady(video) && [adaptor appendPixelBuffer:buffer withPresentationTime:LiveTimeOf(kept)];
            CVPixelBufferRelease(buffer);
        } else {
            written = WaitUntilReady(sound) && [sound appendSampleBuffer:(__bridge CMSampleBufferRef)kept];
        }
        if (!written) {
            NSError *failed = writer.error;
            [writer cancelWriting];
            return failed ?: RecordingError(AVErrorUnknown, NO, @"the Live Photo's movie could not be written");
        }
    }
    CMTime end = CMTimeAdd(last, frame);
    [video markAsFinished];
    [sound markAsFinished];
    [writer endSessionAtSourceTime:end];
    dispatch_semaphore_t done = dispatch_semaphore_create(0);
    [writer finishWritingWithCompletionHandler:^{ dispatch_semaphore_signal(done); }];
    dispatch_semaphore_wait(done, dispatch_time(DISPATCH_TIME_NOW, 60 * NSEC_PER_SEC));
    if (writer.status != AVAssetWriterStatusCompleted) return writer.error ?: RecordingError(AVErrorUnknown, NO, @"the Live Photo's movie was not finished");
    *duration = CMTimeSubtract(end, first);
    *display = CMTimeSubtract(shown, first);
    return nil;
}

static dispatch_queue_t LiveQueue(void) {
    static dispatch_queue_t queue;
    static dispatch_once_t once;
    dispatch_once(&once, ^{ queue = dispatch_queue_create("attrapp-camera.live-photos", DISPATCH_QUEUE_SERIAL); });
    return queue;
}

// The rules for a Live Photo's settings that AVCapturePhotoOutput.h lists, checked as the capture is asked for.
static void CheckLiveSettings(AVCapturePhotoOutput *output, ATSession *state, AVCapturePhotoSettings *settings, id<AVCapturePhotoCaptureDelegate> delegate) {
    NSString *method = @"*** -[AVCapturePhotoOutput capturePhotoWithSettings:delegate:]";
    ATLiveSettings *live = LiveOf(output);
    if (!live.enabled || !LiveSupported(state, OutputsOf(state)))
        [NSException raise:NSInvalidArgumentException format:@"%@ livePhotoCaptureEnabled must be YES when settings.livePhotoMovieFileURL is set", method];
    if (live.suspended)
        [NSException raise:NSInvalidArgumentException format:@"%@ livePhotoCaptureSuspended must be NO when settings.livePhotoMovieFileURL is set", method];
    if (!settings.livePhotoMovieFileURL.isFileURL)
        [NSException raise:NSInvalidArgumentException format:@"%@ settings.livePhotoMovieFileURL must be a file URL", method];
    if (![delegate respondsToSelector:@selector(captureOutput:didFinishProcessingLivePhotoToMovieFileAtURL:duration:photoDisplayTime:resolvedSettings:error:)])
        [NSException raise:NSInvalidArgumentException
                    format:@"%@ the delegate must respond to -captureOutput:didFinishProcessingLivePhotoToMovieFileAtURL:duration:photoDisplayTime:resolvedSettings:error:", method];
}

// Uncompressed photos in the formats a phone's photo output offers, '420v', '420f' and 'BGRA', and bracketed captures
// of up to three photos, the bracket Apple's sample takes once maxBracketedCapturePhotoCount says it may (a phone's own
// number was not read). VisionKit's document camera takes a bracket of that many uncompressed photos for each page,
// and AVFoundation refuses its bracket where the count is 0 (camera-document.md). An output in any other session
// answers as AVFoundation's.
static IMP originalPhotoPixelFormats, originalMaxBracket;
static const NSUInteger MaxBracket = 3;

static NSString *FourCC(OSType code) {
    char text[5] = {(char)(code >> 24), (char)(code >> 16), (char)(code >> 8), (char)code, 0};
    return @(text);
}

static NSArray *PhotoPixelFormats(AVCapturePhotoOutput *output, SEL selector) {
    if (CameraSessionOfOutput(output))
        return @[@(kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange), @(kCVPixelFormatType_420YpCbCr8BiPlanarFullRange), @(kCVPixelFormatType_32BGRA)];
    return ((NSArray *(*)(id, SEL))originalPhotoPixelFormats)(output, selector);
}

static NSUInteger MaxBracketCount(AVCapturePhotoOutput *output, SEL selector) {
    if (CameraSessionOfOutput(output)) return MaxBracket;
    return ((NSUInteger (*)(id, SEL))originalMaxBracket)(output, selector);
}

// The rules for a processed format and a bracket that AVCapturePhotoOutput.h lists, checked as the capture is asked for.
static void CheckFormatAndBracket(AVCapturePhotoOutput *output, AVCapturePhotoSettings *settings) {
    NSString *method = @"*** -[AVCapturePhotoOutput capturePhotoWithSettings:delegate:]";
    NSNumber *pixels = settings.format[(id)kCVPixelBufferPixelFormatTypeKey];
    if (pixels && ![PhotoPixelFormats(output, @selector(availablePhotoPixelFormatTypes)) containsObject:pixels])
        [NSException raise:NSInvalidArgumentException format:@"%@ settings.format's kCVPixelBufferPixelFormatTypeKey must be present in -availablePhotoPixelFormatTypes", method];
    if ([settings isKindOfClass:AVCapturePhotoBracketSettings.class] && ((AVCapturePhotoBracketSettings *)settings).bracketedSettings.count > MaxBracket)
        [NSException raise:NSInvalidArgumentException format:@"%@ bracketedSettings.count must be <= maxBracketedCapturePhotoCount (%lu)", method,
                           (unsigned long)MaxBracket];
}

// A photo's delegate is called on the main queue, as AVFoundation calls it: -[AVCapturePhotoRequest initWithDelegate:…]
// gives the request's delegate storage _dispatch_main_q, whatever AVCapturePhotoOutput.h says ("not necessarily the main
// queue"). VisionKit's document camera lays its views out in -captureOutput:didFinishCaptureForResolvedSettings:error:,
// and that ended the app on the library's own queue (camera-document.md). The work stays on the library's queues; the
// calls keep their order.
static void OnMain(dispatch_block_t call) { dispatch_async(dispatch_get_main_queue(), call); }

// The Exif orientation (kCGImagePropertyOrientation) that shows a picture as the sensor holds it turned by a
// connection's rotation angle clockwise and then mirrored if it is: 1, 6, 3 and 8 for 0, 90, 180 and 270 degrees, and
// 2, 5, 4 and 7 mirrored, as BufferTransform turns a video data output's buffers.
static int ExifOrientationFor(CGFloat angle, BOOL mirrored) {
    static const int plain[] = {1, 6, 3, 8}, mirror[] = {2, 5, 4, 7};
    int quarters = ((int)lround(angle / 90) % 4 + 4) % 4;
    return mirrored ? mirror[quarters] : plain[quarters];
}

// The upright picture as the sensor holds it, on its side: what a photo's pixels are.
static CGImageRef CreateLyingImage(CGImageRef upright) {
    CVPixelBufferRef lying = TurnedPixels(upright, 0, NO, 0, 0);
    CGImageRef image = NULL;
    if (lying) VTCreateCGImageFromCVPixelBuffer(lying, NULL, &image);
    CVPixelBufferRelease(lying);
    return image;
}

static void Capture(AVCapturePhotoOutput *output, SEL selector, AVCapturePhotoSettings *settings, id<AVCapturePhotoCaptureDelegate> delegate) {
    ATSession *state = CameraSessionOfOutput(output);
    if (!state) {
        ((void (*)(id, SEL, id, id))originalCapture)(output, selector, settings, delegate);
        return;
    }
    NSURL *movieURL = settings.livePhotoMovieFileURL;
    if (movieURL) CheckLiveSettings(output, state, settings, delegate);
    CheckFormatAndBracket(output, settings);
    NSArray *brackets = [settings isKindOfClass:AVCapturePhotoBracketSettings.class] ? ((AVCapturePhotoBracketSettings *)settings).bracketedSettings : nil;
    NSNumber *uncompressed = settings.format[(id)kCVPixelBufferPixelFormatTypeKey];
    static dispatch_queue_t photos;
    static dispatch_once_t once;
    dispatch_once(&once, ^{ photos = dispatch_queue_create("attrapp-camera.photos", DISPATCH_QUEUE_SERIAL); });
    dispatch_async(photos, ^{
        // The latest picture; a session that has only just started may wait a little for its first.
        for (int tries = 0; !state.latest && state.running && tries < 50; tries++) usleep(100000);
        CMTime taken = state.latestTime;
        id latest = state.latest;
        ATCameraConnection *turned = ConnectionOfOutput(output, state);
        int orientation = ExifOrientationFor(turned.videoRotationAngle, turned.isVideoMirrored);
        id lying = latest ? CFBridgingRelease(CreateLyingImage((__bridge CGImageRef)latest)) : nil;
        CGImageRef image = (__bridge CGImageRef)lying;
        NSError *error = image ? nil : [NSError errorWithDomain:AVFoundationErrorDomain code:AVErrorSessionNotRunning userInfo:nil];
        CMVideoDimensions size = {image ? (int32_t)CGImageGetWidth(image) : 0, image ? (int32_t)CGImageGetHeight(image) : 0};
        CVPixelBufferRef preview = image && settings.previewPhotoFormat ? PreviewOf(image, settings.previewPhotoFormat) : NULL;
        CMVideoDimensions previewSize = {preview ? (int32_t)CVPixelBufferGetWidth(preview) : 0, preview ? (int32_t)CVPixelBufferGetHeight(preview) : 0};
        NSString *identifier = movieURL ? ContentIdentifierOf(settings) : nil;
        ATResolvedPhotoSettings *resolved = [ATResolvedPhotoSettings for:settings dimensions:size preview:previewSize flash:NO
                                                                    live:movieURL ? SensorSizeOf(state) : (CMVideoDimensions){0, 0}];
        NSUInteger count = brackets.count ?: 1;
        [resolved expect:count];
        NSDictionary *metadata = PhotoMetadataOf(image, orientation, CameraOf(state), [NSDate date], identifier);
        if ([delegate respondsToSelector:@selector(captureOutput:willBeginCaptureForResolvedSettings:)])
            OnMain(^{ [delegate captureOutput:output willBeginCaptureForResolvedSettings:resolved]; });
        if ([delegate respondsToSelector:@selector(captureOutput:willCapturePhotoForResolvedSettings:)])
            OnMain(^{ [delegate captureOutput:output willCapturePhotoForResolvedSettings:resolved]; });
        if ([delegate respondsToSelector:@selector(captureOutput:didCapturePhotoForResolvedSettings:)])
            OnMain(^{ [delegate captureOutput:output didCapturePhotoForResolvedSettings:resolved]; });
        // A bracket's photos are all of the latest picture: an exposure's bias changes nothing in the host's pictures, as
        // a flash changes nothing in them.
        for (NSUInteger index = 0; index < count && [delegate respondsToSelector:@selector(captureOutput:didFinishProcessingPhoto:error:)]; index++) {
            CVPixelBufferRef pixels = image && uncompressed ? PreviewOf(image, @{(id)kCVPixelBufferPixelFormatTypeKey: uncompressed}) : NULL;
            ATCapturePhoto *photo = [ATCapturePhoto of:image metadata:metadata data:image ? PhotoDataOf(image, metadata, settings) : nil
                                                preview:preview settings:resolved];
            [photo setPixels:pixels count:(NSInteger)index + 1 sequence:brackets ? (NSInteger)index + 1 : 0 bracket:brackets ? brackets[index] : nil];
            CVPixelBufferRelease(pixels);
            OnMain(^{ [delegate captureOutput:output didFinishProcessingPhoto:photo error:error]; });
        }
        CVPixelBufferRelease(preview);
        NSDictionary *tiff = metadata[(id)kCGImagePropertyTIFFDictionary];
        Say(@"%@, %d x %d, %@, orientation %d, %@ %@ %@, %@%@%@", count > 1 ? [NSString stringWithFormat:@"a bracket of %lu photos", (unsigned long)count] : @"a photo",
            size.width, size.height, uncompressed ? [NSString stringWithFormat:@"uncompressed '%@'", FourCC(uncompressed.unsignedIntValue)] : AsksForHEIC(settings) ? @"HEIC" : @"JPEG",
            orientation, tiff[(id)kCGImagePropertyTIFFMake], tiff[(id)kCGImagePropertyTIFFModel], tiff[(id)kCGImagePropertyTIFFSoftware],
            tiff[(id)kCGImagePropertyTIFFDateTime],
            previewSize.width ? [NSString stringWithFormat:@", with a preview of %d x %d", previewSize.width, previewSize.height] : @"",
            movieURL ? @", a Live Photo" : @"");
        if (!movieURL || error) {
            if (movieURL)
                OnMain(^{
                    [delegate captureOutput:output didFinishProcessingLivePhotoToMovieFileAtURL:movieURL duration:kCMTimeInvalid photoDisplayTime:kCMTimeInvalid
                           resolvedSettings:resolved error:error];
                });
            if ([delegate respondsToSelector:@selector(captureOutput:didFinishCaptureForResolvedSettings:error:)])
                OnMain(^{ [delegate captureOutput:output didFinishCaptureForResolvedSettings:resolved error:error]; });
            return;
        }
        // The Live Photo's movie: the pictures and sound kept from the 1.5 s before the photo, and those of the 1.5 s
        // after it as they come; then written, and the delegate told, as AVFoundation tells it, before the capture's end.
        ATCameraConnection *connection = ConnectionOfOutput(output, state);
        ATLiveMovie *movie = [ATLiveMovie new];
        movie.photo = taken;
        movie.end = CMTimeAdd(taken, CMTimeMakeWithSeconds(LiveSeconds, 600));
        movie.pictures = [NSMutableArray array];
        movie.sounds = [NSMutableArray array];
        movie.gathered = ^(ATLiveMovie *gathered) {
            dispatch_async(LiveQueue(), ^{
                if ([delegate respondsToSelector:@selector(captureOutput:didFinishRecordingLivePhotoMovieForEventualFileAtURL:resolvedSettings:)])
                    OnMain(^{ [delegate captureOutput:output didFinishRecordingLivePhotoMovieForEventualFileAtURL:movieURL resolvedSettings:resolved]; });
                CMTime duration = kCMTimeInvalid, display = kCMTimeInvalid;
                NSError *failed = WriteLiveMovie(gathered, movieURL, settings, state, connection, identifier, &duration, &display);
                Say(@"a Live Photo's movie, %lu pictures and %lu sounds, %.2f s, the photo at %.2f s%@", (unsigned long)gathered.pictures.count,
                    (unsigned long)gathered.sounds.count, CMTimeGetSeconds(duration), CMTimeGetSeconds(display),
                    failed ? [NSString stringWithFormat:@": %@", failed.localizedFailureReason ?: failed.localizedDescription] : @"");
                OnMain(^{
                    [delegate captureOutput:output didFinishProcessingLivePhotoToMovieFileAtURL:movieURL duration:duration photoDisplayTime:display
                           resolvedSettings:resolved error:failed];
                    if ([delegate respondsToSelector:@selector(captureOutput:didFinishCaptureForResolvedSettings:error:)])
                        [delegate captureOutput:output didFinishCaptureForResolvedSettings:resolved error:failed];
                });
            });
        };
        CMTime start = CMTimeSubtract(taken, CMTimeMakeWithSeconds(LiveSeconds, 600));
        @synchronized (state.livePhotoMovies) {
            for (NSArray *picture in state.livePictures)
                if (CMTimeCompare(LiveTimeOf(picture), start) >= 0) [movie.pictures addObject:picture];
            for (id sample in state.liveSounds)
                if (CMTimeCompare(LiveTimeOf(sample), start) >= 0) [movie.sounds addObject:sample];
            [state.livePhotoMovies addObject:movie];
        }
        // Where no picture comes after its end, a movie ends a little later with what it has.
        dispatch_after(dispatch_time(DISPATCH_TIME_NOW, (int64_t)((LiveSeconds + 2) * NSEC_PER_SEC)), LiveQueue(), ^{
            BOOL open;
            @synchronized (state.livePhotoMovies) {
                open = [state.livePhotoMovies containsObject:movie];
                [state.livePhotoMovies removeObject:movie];
            }
            if (open) CloseLive(movie);
        });
    });
}

// Live Photo capture on a photo output in a session with attrapp's camera, as AVCapturePhotoOutput.h describes it; an
// output in any other session answers as AVFoundation's.
static IMP originalLiveSupported, originalLiveEnabled, originalSetLiveEnabled, originalLiveSuspended, originalSetLiveSuspended, originalLiveTrimming,
    originalSetLiveTrimming, originalLiveCodecs;

static BOOL LiveCaptureSupported(AVCapturePhotoOutput *output, SEL selector) {
    ATSession *state = CameraSessionOfOutput(output);
    if (!state) return ((BOOL (*)(id, SEL))originalLiveSupported)(output, selector);
    return LiveSupported(state, OutputsOf(state));
}

// "When this property changes from YES to NO, livePhotoCaptureEnabled also reverts to NO."
static BOOL LiveCaptureEnabled(AVCapturePhotoOutput *output, SEL selector) {
    ATSession *state = CameraSessionOfOutput(output);
    if (!state) return ((BOOL (*)(id, SEL))originalLiveEnabled)(output, selector);
    ATLiveSettings *live = LiveOf(output);
    if (live.enabled && !LiveSupported(state, OutputsOf(state))) live.enabled = NO;
    return live.enabled;
}

// "This property may only be set to YES if livePhotoCaptureSupported is YES."
static void SetLiveCaptureEnabled(AVCapturePhotoOutput *output, SEL selector, BOOL enabled) {
    ATSession *state = CameraSessionOfOutput(output);
    if (!state) {
        ((void (*)(id, SEL, BOOL))originalSetLiveEnabled)(output, selector, enabled);
        return;
    }
    if (enabled && !LiveSupported(state, OutputsOf(state)))
        [NSException raise:NSInvalidArgumentException format:@"*** -[AVCapturePhotoOutput setLivePhotoCaptureEnabled:] Live Photo capture is not supported"];
    ATLiveSettings *live = LiveOf(output);
    if (live.enabled == enabled) return;
    live.enabled = enabled;
    if (!enabled) {
        live.suspended = NO;
        EndLive(state);
    }
    Say(@"the app %@ Live Photos", enabled ? @"takes" : @"no longer takes");
}

static BOOL LiveCaptureSuspended(AVCapturePhotoOutput *output, SEL selector) {
    ATSession *state = CameraSessionOfOutput(output);
    if (!state) return ((BOOL (*)(id, SEL))originalLiveSuspended)(output, selector);
    return LiveOf(output).suspended;
}

// Suspended, the movies still gathering are trimmed to now, and those after it have nothing from before it.
static void SetLiveCaptureSuspended(AVCapturePhotoOutput *output, SEL selector, BOOL suspended) {
    ATSession *state = CameraSessionOfOutput(output);
    if (!state) {
        ((void (*)(id, SEL, BOOL))originalSetLiveSuspended)(output, selector, suspended);
        return;
    }
    ATLiveSettings *live = LiveOf(output);
    if (suspended && !live.enabled)
        [NSException raise:NSInvalidArgumentException format:@"*** -[AVCapturePhotoOutput setLivePhotoCaptureSuspended:] livePhotoCaptureEnabled must be YES"];
    if (live.suspended == suspended) return;
    live.suspended = suspended;
    if (suspended) EndLive(state);
}

// "This property defaults to YES when livePhotoCaptureSupported is YES." The library trims nothing: its camera does not
// move.
static BOOL LiveTrimming(AVCapturePhotoOutput *output, SEL selector) {
    ATSession *state = CameraSessionOfOutput(output);
    if (!state) return ((BOOL (*)(id, SEL))originalLiveTrimming)(output, selector);
    ATLiveSettings *live = LiveOf(output);
    return live.trimmingSet ? live.trimming : LiveSupported(state, OutputsOf(state));
}

static void SetLiveTrimming(AVCapturePhotoOutput *output, SEL selector, BOOL trimming) {
    ATSession *state = CameraSessionOfOutput(output);
    if (!state) {
        ((void (*)(id, SEL, BOOL))originalSetLiveTrimming)(output, selector, trimming);
        return;
    }
    ATLiveSettings *live = LiveOf(output);
    live.trimmingSet = YES;
    live.trimming = trimming;
}

// The codecs a Live Photo's movie may have: those movies are recorded with.
static NSArray<AVVideoCodecType> *LiveCodecs(AVCapturePhotoOutput *output, SEL selector) {
    if (CameraSessionOfOutput(output)) return MovieCodecs();
    return ((NSArray *(*)(id, SEL))originalLiveCodecs)(output, selector);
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

// The largest photo an output takes may be set only once the output is connected to a camera with an active format,
// which AVFoundation asks its own capture session for. With attrapp's camera the size is kept for the output, checked
// against the camera's active format as AVFoundation checks it; until it is set it is the largest the format takes.
static IMP originalSetMaxPhotoDimensions, originalMaxPhotoDimensions;

static void SetMaxPhotoDimensions(AVCapturePhotoOutput *output, SEL selector, CMVideoDimensions dimensions) {
    ATSession *state = CameraSessionOfOutput(output);
    if (!state) {
        ((void (*)(id, SEL, CMVideoDimensions))originalSetMaxPhotoDimensions)(output, selector, dimensions);
        return;
    }
    BOOL supported = NO;
    for (NSValue *each in CameraOf(state).activeFormat.supportedMaxPhotoDimensions) {
        CMVideoDimensions size;
        [each getValue:&size];
        supported = supported || (size.width == dimensions.width && size.height == dimensions.height);
    }
    if (!supported)
        [NSException raise:NSInvalidArgumentException format:@"*** -[AVCapturePhotoOutput setMaxPhotoDimensions:] %d x %d is not one of the active format's supportedMaxPhotoDimensions",
                                                             dimensions.width, dimensions.height];
    objc_setAssociatedObject(output, &MaxPhotoKey, [NSValue valueWithBytes:&dimensions objCType:@encode(CMVideoDimensions)], OBJC_ASSOCIATION_RETAIN);
}

static CMVideoDimensions MaxPhotoDimensions(AVCapturePhotoOutput *output, SEL selector) {
    ATSession *state = CameraSessionOfOutput(output);
    if (!state) return ((CMVideoDimensions (*)(id, SEL))originalMaxPhotoDimensions)(output, selector);
    CMVideoDimensions dimensions = {0, 0};
    NSValue *kept = objc_getAssociatedObject(output, &MaxPhotoKey) ?: CameraOf(state).activeFormat.supportedMaxPhotoDimensions.lastObject;
    [kept getValue:&dimensions];
    return dimensions;
}

// AVCaptureMovieFileOutput: its recordings above, while its session has attrapp's camera; an output the library has
// not recorded with answers as AVFoundation's.

static IMP originalStartRecording, originalStopRecording, originalIsRecording, originalOutputFileURL, originalRecordedDuration,
    originalRecordedFileSize, originalPauseRecording, originalResumeRecording, originalIsRecordingPaused, originalMovieCodecs, originalMovieSettings,
    originalSetMovieSettings, originalMovieSettingsKeys;

// The codecs a movie is recorded with: a phone's, HEVC and then H.264, where the device's VideoToolbox has an encoder.
static NSArray<AVVideoCodecType> *MovieCodecs(void) {
    static NSArray<AVVideoCodecType> *codecs;
    static dispatch_once_t once;
    dispatch_once(&once, ^{
        NSMutableSet<NSNumber *> *types = [NSMutableSet set];
        CFArrayRef encoders = NULL;
        if (VTCopyVideoEncoderList(NULL, &encoders) == noErr && encoders) {
            for (NSDictionary *encoder in (__bridge NSArray *)encoders)
                if (encoder[(id)kVTVideoEncoderList_CodecType]) [types addObject:encoder[(id)kVTVideoEncoderList_CodecType]];
            CFRelease(encoders);
        }
        NSMutableArray<AVVideoCodecType> *found = [NSMutableArray array];
        if ([types containsObject:@(kCMVideoCodecType_HEVC)]) [found addObject:AVVideoCodecTypeHEVC];
        if ([types containsObject:@(kCMVideoCodecType_H264)]) [found addObject:AVVideoCodecTypeH264];
        codecs = found;
        Say(@"movies are recorded with %@", found.count ? [found componentsJoinedByString:@" or "] : @"nothing: the device has no encoder");
    });
    return codecs;
}

static NSDictionary<NSString *, id> *MovieSettingsOf(AVCaptureMovieFileOutput *output, ATSession *state) {
    NSMutableDictionary<NSString *, id> *settings = [objc_getAssociatedObject(output, &MovieSettingsKey) mutableCopy] ?: [NSMutableDictionary dictionary];
    if (!settings[AVVideoCodecKey]) settings[AVVideoCodecKey] = MovieCodecs().firstObject ?: AVVideoCodecTypeH264;
    CMVideoDimensions size = SensorSizeOf(state);
    settings[AVVideoWidthKey] = @(size.width);
    settings[AVVideoHeightKey] = @(size.height);
    return settings;
}

// The transform of a track WIDTH x HEIGHT that lies as the sensor does, to be seen turned ANGLE clockwise.
static CGAffineTransform TrackTransform(CGFloat angle, int32_t width, int32_t height) {
    switch (((int)lround(angle / 90) % 4 + 4) % 4) {
        case 1: return CGAffineTransformMake(0, 1, -1, 0, height, 0);
        case 2: return CGAffineTransformMake(-1, 0, 0, -1, width, height);
        case 3: return CGAffineTransformMake(0, -1, 1, 0, 0, width);
        default: return CGAffineTransformIdentity;
    }
}

// The files of the movies the library recorded, for CameraUI's video properties (VideoClientProperties).
static NSMutableSet<NSString *> *RecordedPaths(void) {
    static NSMutableSet<NSString *> *paths;
    static dispatch_once_t once;
    dispatch_once(&once, ^{ paths = [NSMutableSet set]; });
    return paths;
}

static BOOL RecordedHere(NSURL *url) {
    NSString *path = url.path.stringByStandardizingPath;
    @synchronized (RecordedPaths()) { return path && [RecordedPaths() containsObject:path]; }
}

// A recording in a session with attrapp's camera, its microphone or both: a movie of the pictures with the sound where
// there is a microphone, or of the sound alone where there is no camera.
static void StartRecording(AVCaptureMovieFileOutput *output, SEL selector, NSURL *url, id<AVCaptureFileOutputRecordingDelegate> delegate) {
    ATSession *state = LibrarySessionOfOutput(output);
    if (!state) {
        ((void (*)(id, SEL, id, id))originalStartRecording)(output, selector, url, delegate);
        return;
    }
    NSString *method = @"*** -[AVCaptureMovieFileOutput startRecordingToOutputFileURL:recordingDelegate:]";
    if (!url.isFileURL) [NSException raise:NSInvalidArgumentException format:@"%@ %@ is not a file URL", method, url];
    if (!delegate) [NSException raise:NSInvalidArgumentException format:@"%@ a recording delegate is required", method];
    if (!state.running) [NSException raise:NSInvalidArgumentException format:@"%@ No active/enabled connections", method];
    ATRecording *previous = objc_getAssociatedObject(output, &RecordingKey);
    if (previous && !previous.stopping) FinishRecording(output, previous, nil, kCMTimeInvalid);
    // Pictures where the output has the camera's connection, sound where it has the microphone's.
    ATCameraConnection *connection = state.input ? ConnectionOfOutput(output, state) : nil;
    BOOL sound = SoundConnectionIfAny(output, state) != nil;
    ATRecording *recording = [ATRecording new];
    recording.url = url;
    recording.delegate = delegate;
    recording.connections = output.connections;
    recording.queue = dispatch_queue_create("attrapp-camera.movie", DISPATCH_QUEUE_SERIAL);
    if (connection) {
        recording.size = SensorSizeOf(state);
        recording.mirrored = connection.isVideoMirrored;
    }
    recording.first = recording.last = recording.duration = recording.pausedAt = recording.pausedFor = recording.stoppedAt = kCMTimeZero;
    objc_setAssociatedObject(output, &RecordingKey, recording, OBJC_ASSOCIATION_RETAIN);
    @synchronized (RecordedPaths()) { [RecordedPaths() addObject:url.path.stringByStandardizingPath]; }
    if ([NSFileManager.defaultManager fileExistsAtPath:url.path]) {
        FinishRecording(output, recording, RecordingError(AVErrorFileAlreadyExists, NO, @"a file is already at the recording's URL"), kCMTimeInvalid);
        return;
    }
    NSError *error = nil;
    AVAssetWriter *writer = [AVAssetWriter assetWriterWithURL:url fileType:AVFileTypeQuickTimeMovie error:&error];
    @try {
        if (connection) {
            AVAssetWriterInput *video = [AVAssetWriterInput assetWriterInputWithMediaType:AVMediaTypeVideo outputSettings:MovieSettingsOf(output, state)];
            video.expectsMediaDataInRealTime = YES;
            video.transform = TrackTransform(connection.videoRotationAngle, recording.size.width, recording.size.height);
            NSDictionary *pixels = @{(id)kCVPixelBufferPixelFormatTypeKey: @(kCVPixelFormatType_32BGRA), (id)kCVPixelBufferWidthKey: @(recording.size.width),
                                     (id)kCVPixelBufferHeightKey: @(recording.size.height)};
            recording.adaptor = [AVAssetWriterInputPixelBufferAdaptor assetWriterInputPixelBufferAdaptorWithAssetWriterInput:video sourcePixelBufferAttributes:pixels];
            recording.video = video;
            if (writer && [writer canAddInput:video]) [writer addInput:video];
        }
        if (sound) {
            NSDictionary *settings = SoundSettingsOf(output);
            AVAssetWriterInput *sound = [AVAssetWriterInput assetWriterInputWithMediaType:AVMediaTypeAudio outputSettings:settings.count ? settings : nil
                                                                         sourceFormatHint:HeardDescription()];
            sound.expectsMediaDataInRealTime = YES;
            recording.sound = sound;
            if (writer && [writer canAddInput:sound]) [writer addInput:sound];
        }
        writer.metadata = output.metadata ?: @[];
        writer.movieFragmentInterval = output.movieFragmentInterval;
    } @catch (NSException *exception) {
        error = RecordingError(AVErrorUnknown, NO, exception.reason ?: exception.name);
        writer = nil;
    }
    if (!writer || writer.inputs.count != (recording.video ? 1 : 0) + (recording.sound ? 1 : 0) || ![writer startWriting]) {
        FinishRecording(output, recording, writer.error ?: error ?: RecordingError(AVErrorUnknown, NO, @"the movie could not be written"), kCMTimeInvalid);
        return;
    }
    recording.writer = writer;
}

static void StopRecording(AVCaptureMovieFileOutput *output, SEL selector) {
    ATRecording *recording = objc_getAssociatedObject(output, &RecordingKey);
    if (!recording) {
        ((void (*)(id, SEL))originalStopRecording)(output, selector);
        return;
    }
    FinishRecording(output, recording, nil, kCMTimeInvalid);
}

static BOOL IsRecording(AVCaptureMovieFileOutput *output, SEL selector) {
    ATRecording *recording = objc_getAssociatedObject(output, &RecordingKey);
    return recording ? SaysRecording(recording) : ((BOOL (*)(id, SEL))originalIsRecording)(output, selector);
}

static NSURL *OutputFileURL(AVCaptureMovieFileOutput *output, SEL selector) {
    ATRecording *recording = objc_getAssociatedObject(output, &RecordingKey);
    if (!recording) return ((NSURL *(*)(id, SEL))originalOutputFileURL)(output, selector);
    return recording.ended ? nil : recording.url;
}

static CMTime RecordedDuration(AVCaptureMovieFileOutput *output, SEL selector) {
    ATRecording *recording = objc_getAssociatedObject(output, &RecordingKey);
    if (!recording) return ((CMTime (*)(id, SEL))originalRecordedDuration)(output, selector);
    if (!recording.started) return kCMTimeZero;
    return CMTimeCompare(recording.duration, kCMTimeZero) > 0 ? recording.duration : CMTimeSubtract(recording.last, recording.first);
}

static int64_t RecordedFileSize(AVCaptureMovieFileOutput *output, SEL selector) {
    ATRecording *recording = objc_getAssociatedObject(output, &RecordingKey);
    return recording ? FileSizeOf(recording.url) : ((int64_t (*)(id, SEL))originalRecordedFileSize)(output, selector);
}

// Pausing leaves the pictures out until the recording resumes, and the file's clock with them.
static void TellPausedOrResumed(AVCaptureMovieFileOutput *output, ATRecording *recording, SEL told) {
    id<AVCaptureFileOutputRecordingDelegate> delegate = recording.delegate;
    BOOL paused = told == @selector(captureOutput:didPauseRecordingToOutputFileAtURL:fromConnections:);
    dispatch_async(dispatch_get_global_queue(QOS_CLASS_USER_INITIATED, 0), ^{
        if ([delegate respondsToSelector:told])
            ((void (*)(id, SEL, id, id, id))objc_msgSend)(delegate, told, output, recording.url, recording.connections);
        ChangeRecording(output, recording, NO, !recording.ended && recording.toldPaused != paused, ^{ recording.toldPaused = paused; });
    });
}

static void PauseRecording(AVCaptureMovieFileOutput *output, SEL selector) {
    ATRecording *recording = objc_getAssociatedObject(output, &RecordingKey);
    if (!recording) {
        ((void (*)(id, SEL))originalPauseRecording)(output, selector);
        return;
    }
    @synchronized (recording) {
        if (recording.stopping || recording.paused) return;
        recording.paused = YES;
        recording.pausedAt = CMClockGetTime(CMClockGetHostTimeClock());
    }
    TellPausedOrResumed(output, recording, @selector(captureOutput:didPauseRecordingToOutputFileAtURL:fromConnections:));
}

static void ResumeRecording(AVCaptureMovieFileOutput *output, SEL selector) {
    ATRecording *recording = objc_getAssociatedObject(output, &RecordingKey);
    if (!recording) {
        ((void (*)(id, SEL))originalResumeRecording)(output, selector);
        return;
    }
    @synchronized (recording) {
        if (recording.stopping || !recording.paused) return;
        recording.pausedFor = CMTimeAdd(recording.pausedFor, CMTimeSubtract(CMClockGetTime(CMClockGetHostTimeClock()), recording.pausedAt));
        recording.paused = NO;
    }
    TellPausedOrResumed(output, recording, @selector(captureOutput:didResumeRecordingToOutputFileAtURL:fromConnections:));
}

static BOOL IsRecordingPaused(AVCaptureMovieFileOutput *output, SEL selector) {
    ATRecording *recording = objc_getAssociatedObject(output, &RecordingKey);
    return recording ? SaysPaused(recording) : ((BOOL (*)(id, SEL))originalIsRecordingPaused)(output, selector);
}

static NSArray<AVVideoCodecType> *AvailableMovieCodecs(AVCaptureMovieFileOutput *output, SEL selector) {
    return LibrarySessionOfOutput(output) ? MovieCodecs() : ((NSArray *(*)(id, SEL))originalMovieCodecs)(output, selector);
}

// The settings for each of the output's connections: the pictures' for the camera's, the sound's for the microphone's.
static NSDictionary *MovieSettings(AVCaptureMovieFileOutput *output, SEL selector, AVCaptureConnection *connection) {
    ATSession *state = LibrarySessionOfOutput(output);
    if (state && [connection isKindOfClass:ATCameraConnection.class])
        return [(ATCameraConnection *)connection carriesSound] ? SoundSettingsOf(output) : MovieSettingsOf(output, state);
    return ((NSDictionary *(*)(id, SEL, id))originalMovieSettings)(output, selector, connection);
}

static void SetMovieSettings(AVCaptureMovieFileOutput *output, SEL selector, NSDictionary *settings, AVCaptureConnection *connection) {
    if (!LibrarySessionOfOutput(output) || ![connection isKindOfClass:ATCameraConnection.class]) {
        ((void (*)(id, SEL, id, id))originalSetMovieSettings)(output, selector, settings, connection);
        return;
    }
    if ([(ATCameraConnection *)connection carriesSound]) {
        objc_setAssociatedObject(output, &SoundSettingsKey, [settings copy], OBJC_ASSOCIATION_RETAIN);     // nil: the AAC again
        return;
    }
    NSString *codec = settings[AVVideoCodecKey];
    if (codec && ![MovieCodecs() containsObject:codec])
        [NSException raise:NSInvalidArgumentException format:@"*** -[AVCaptureMovieFileOutput setOutputSettings:forConnection:] Unsupported value for AVVideoCodecKey %@ - use -availableVideoCodecTypes", codec];
    objc_setAssociatedObject(output, &MovieSettingsKey, [settings copy], OBJC_ASSOCIATION_RETAIN);     // nil: the defaults again
}

static NSArray<NSString *> *MovieSettingsKeys(AVCaptureMovieFileOutput *output, SEL selector, AVCaptureConnection *connection) {
    if (LibrarySessionOfOutput(output) && [connection isKindOfClass:ATCameraConnection.class])
        return [(ATCameraConnection *)connection carriesSound] ? @[AVFormatIDKey, AVSampleRateKey, AVNumberOfChannelsKey, AVEncoderBitRateKey]
                                                               : @[AVVideoCodecKey, AVVideoCompressionPropertiesKey];
    return ((NSArray *(*)(id, SEL, id))originalMovieSettingsKeys)(output, selector, connection);
}

// AVCaptureVideoPreviewLayer.

static IMP originalLayerWithSession, originalLayerWithSessionNoConnection, originalLayerInit, originalLayerInitNoConnection, originalSetSession,
    originalSetSessionNoConnection, originalLayerConnection,
    originalPreviewing, originalPointOfInterest, originalPointForPointOfInterest, originalRectOfInterest, originalRectForRectOfInterest, originalTransformed;

// A preview layer of a session: with its connection it shows the session's camera, in a multi-camera session the
// first camera put in, as AVFoundation connects it to the first port that fits (inferred, not compared with a phone);
// with none it shows nothing until the app connects it.
static void Watch(AVCaptureVideoPreviewLayer *layer, AVCaptureSession *session, BOOL connected) {
    if (!session) return;
    ATSession *state = StateOf(session);
    objc_setAssociatedObject(layer, &ExplicitKey, connected ? nil : @YES, OBJC_ASSOCIATION_RETAIN);
    ATSession *shown = connected ? (SharesOf(state).firstObject ?: state) : state;
    [shown.layers addObject:layer];
    Remember(layer, &LayerKey, shown);
    if (shown.latest) Show(shown, shown.latest);
}

static id LayerWithSession(Class class, SEL selector, AVCaptureSession *session) {
    AVCaptureVideoPreviewLayer *layer = ((id (*)(Class, SEL, id))originalLayerWithSession)(class, selector, session);
    Watch(layer, session, YES);
    return layer;
}

static id LayerWithSessionNoConnection(Class class, SEL selector, AVCaptureSession *session) {
    AVCaptureVideoPreviewLayer *layer = ((id (*)(Class, SEL, id))originalLayerWithSessionNoConnection)(class, selector, session);
    Watch(layer, session, NO);
    return layer;
}

typedef id (*LayerInitializer)(id NS_RELEASES_ARGUMENT, SEL, AVCaptureSession *) NS_RETURNS_RETAINED;
static id LayerInit(id NS_RELEASES_ARGUMENT layer, SEL selector, AVCaptureSession *session) NS_RETURNS_RETAINED;
static id LayerInit(id NS_RELEASES_ARGUMENT layer, SEL selector, AVCaptureSession *session) {
    id made = ((LayerInitializer)originalLayerInit)(layer, selector, session);
    Watch(made, session, YES);
    return made;
}

static id LayerInitNoConnection(id NS_RELEASES_ARGUMENT layer, SEL selector, AVCaptureSession *session) NS_RETURNS_RETAINED;
static id LayerInitNoConnection(id NS_RELEASES_ARGUMENT layer, SEL selector, AVCaptureSession *session) {
    id made = ((LayerInitializer)originalLayerInitNoConnection)(layer, selector, session);
    Watch(made, session, NO);
    return made;
}

static void SetSession(AVCaptureVideoPreviewLayer *layer, SEL selector, AVCaptureSession *session) {
    ((void (*)(id, SEL, id))originalSetSession)(layer, selector, session);
    Watch(layer, session, YES);
}

static void SetSessionNoConnection(AVCaptureVideoPreviewLayer *layer, SEL selector, AVCaptureSession *session) {
    ((void (*)(id, SEL, id))originalSetSessionNoConnection)(layer, selector, session);
    Watch(layer, session, NO);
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

// A face as the layer shows it: its box in the layer's points and its angles as seen there, so that a face shown
// upright has a roll of about 0. AVFoundation's own derivation adds the layer's turn to the roll and mirrors both
// angles where the layer mirrors (-[AVMetadataFaceObject initDerivedMetadataObjectFromMetadataObject:withTransform:
// isVideoMirrored:rollAdjustment:], camera-views-148); this does as much from the upright picture.
static AVMetadataFaceObject *ShownFace(AVMetadataFaceObject *face, AVCaptureVideoPreviewLayer *layer, ATSession *state) {
    BOOL mirrored = LayerMirrored(layer, state);
    CGRect bounds = RectAround(LayerPointOf(face.bounds.origin, layer, state),
                               LayerPointOf(CGPointMake(CGRectGetMaxX(face.bounds), CGRectGetMaxY(face.bounds)), layer, state));
    CGFloat roll = face.hasRollAngle ? UprightRollOf(face.rollAngle) : 0, yaw = face.hasYawAngle ? face.yawAngle : 0;
    return FaceObject(face.faceID, face.hasRollAngle, Degrees(mirrored ? -roll : roll), face.hasYawAngle, Degrees(mirrored ? -yaw : yaw),
                      face.time, face.duration, bounds);
}

// A body, a cat, a dog or a salient object as the layer shows it: its box in the layer's points, its number kept.
static AVMetadataObject *ShownBody(AVMetadataObject *object, AVCaptureVideoPreviewLayer *layer, ATSession *state) {
    CGRect bounds = RectAround(LayerPointOf(object.bounds.origin, layer, state),
                               LayerPointOf(CGPointMake(CGRectGetMaxX(object.bounds), CGRectGetMaxY(object.bounds)), layer, state));
    NSInteger number = [object isKindOfClass:AVMetadataBodyObject.class] ? ((AVMetadataBodyObject *)object).bodyID
                                                                         : ((AVMetadataSalientObject *)object).objectID;
    return BodyObject(object.type, number, object.time, object.duration, bounds);
}

static AVMetadataObject *Transformed(AVCaptureVideoPreviewLayer *layer, SEL selector, AVMetadataObject *object) {
    ATSession *state = CameraSessionOfLayer(layer);
    if (state && [object isKindOfClass:AVMetadataFaceObject.class]) return ShownFace((AVMetadataFaceObject *)object, layer, state);
    if (state && BodyClasses()[object.type] && ([object isKindOfClass:AVMetadataBodyObject.class] || [object isKindOfClass:AVMetadataSalientObject.class]))
        return ShownBody(object, layer, state);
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
        Class coordinator = objc_getClass("AVCaptureDeviceRotationCoordinator");
        if (coordinator) {
            originalHorizonPreview = Replace(coordinator, @selector(videoRotationAngleForHorizonLevelPreview), (IMP)HorizonPreview);
            originalHorizonCapture = Replace(coordinator, @selector(videoRotationAngleForHorizonLevelCapture), (IMP)HorizonCapture);
        }
        Class scanner = objc_getClass("VKDataScannerViewControllerBridge");
        if (scanner) originalScanningSupported = ReplaceClassMethod(scanner, @selector(isSupported), (IMP)ScanningSupported);
        Class picker = UIImagePickerController.class;
        originalCameraDeviceAvailable = ReplaceClassMethod(picker, @selector(isCameraDeviceAvailable:), (IMP)CameraDeviceAvailable);
        SEL mediaAvailable = NSSelectorFromString(@"_isMediaTypeAvailable:forSource:");
        if ([picker respondsToSelector:mediaAvailable]) originalMediaTypeAvailable = ReplaceClassMethod(picker, mediaAvailable, (IMP)MediaTypeAvailable);
        Class request = objc_getClass("VNRequest");
        SEL perform = NSSelectorFromString(@"performInContext:error:");
        if (request && [request instancesRespondToSelector:perform]) originalPerformInContext = Replace(request, perform, (IMP)PerformInContext);
        // VisionKit's document camera finds its pages by Vision's document segmentation where MobileGestalt says the
        // device has what that takes and its own setting allows it (UseDocumentSegmentationRequest in the defaults of
        // com.apple.DocumentCamera, YES unless set), and otherwise by Vision's rectangle detector, its way on a phone
        // without it. In a Simulator Vision's segmentation is offered the CPU alone and there finds a band along the
        // bottom of any picture: of a sheet drawn in the app as of the camera's frames, where the Mac's Vision finds the
        // sheet (camera-document.md). With attrapp's camera in the app the setting is NO, registered and not written, so
        // that DocumentCamera's own rectangle detection, with its own values, finds the pages.
        [[[NSUserDefaults alloc] initWithSuiteName:@"com.apple.DocumentCamera"] registerDefaults:@{@"UseDocumentSegmentationRequest": @NO}];
        originalWithUniqueID = ReplaceClassMethod(device, @selector(deviceWithUniqueID:), (IMP)DeviceWithUniqueID);
        if ([device respondsToSelector:@selector(systemPreferredCamera)]) {
            originalSystemPreferred = ReplaceClassMethod(device, @selector(systemPreferredCamera), (IMP)SystemPreferred);
            originalUserPreferred = ReplaceClassMethod(device, @selector(userPreferredCamera), (IMP)UserPreferred);
        }

        Class discovery = AVCaptureDeviceDiscoverySession.class;
        originalDiscovery = ReplaceClassMethod(discovery, @selector(discoverySessionWithDeviceTypes:mediaType:position:), (IMP)Discovery);
        originalDiscoveredDevices = Replace(discovery, @selector(devices), (IMP)DiscoveredDevices);
        originalSupportedSets = Replace(discovery, @selector(supportedMultiCamDeviceSets), (IMP)SupportedSets);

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
        originalSessionInit = Replace(session, @selector(init), (IMP)SessionInit);
        originalPostRuntimeError = Replace(session, NSSelectorFromString(@"_postRuntimeError:"), (IMP)PostRuntimeError);
        originalAddInputWithNoConnections = Replace(session, @selector(addInputWithNoConnections:), (IMP)AddInputWithNoConnections);
        originalAddOutputWithNoConnections = Replace(session, @selector(addOutputWithNoConnections:), (IMP)AddOutputWithNoConnections);
        originalCanAddConnection = Replace(session, @selector(canAddConnection:), (IMP)CanAddConnection);
        originalAddConnection = Replace(session, @selector(addConnection:), (IMP)AddConnection);
        originalRemoveConnection = Replace(session, @selector(removeConnection:), (IMP)RemoveConnection);

        Class connection = AVCaptureConnection.class;
        originalConnectionInitPorts = Replace(connection, @selector(initWithInputPorts:output:), (IMP)ConnectionInitWithPorts);
        originalConnectionInitLayer = Replace(connection, @selector(initWithInputPort:videoPreviewLayer:), (IMP)ConnectionInitWithLayer);
        originalConnectionWithPorts = ReplaceClassMethod(connection, @selector(connectionWithInputPorts:output:), (IMP)ConnectionWithPorts);
        originalConnectionWithLayer = ReplaceClassMethod(connection, @selector(connectionWithInputPort:videoPreviewLayer:), (IMP)ConnectionWithLayer);

        Class output = AVCaptureOutput.class;
        originalConnections = Replace(output, @selector(connections), (IMP)Connections);
        originalConnectionWithType = Replace(output, @selector(connectionWithMediaType:), (IMP)ConnectionWithType);
        Class video = AVCaptureVideoDataOutput.class;
        originalSetVideoSettings = Replace(video, @selector(setVideoSettings:), (IMP)SetVideoSettings);
        originalVideoSettings = Replace(video, @selector(videoSettings), (IMP)VideoSettings);
        originalPixelFormats = Replace(video, @selector(availableVideoCVPixelFormatTypes), (IMP)PixelFormats);
        if ([video instancesRespondToSelector:NSSelectorFromString(@"setSceneStabilityMetadataEnabled:")]) {
            Replace(video, NSSelectorFromString(@"isSceneStabilityMetadataSupported"), (IMP)StabilitySupported);
            Replace(video, NSSelectorFromString(@"isSceneStabilityMetadataEnabled"), (IMP)StabilityEnabled);
            Replace(video, NSSelectorFromString(@"setSceneStabilityMetadataEnabled:"), (IMP)SetStabilityEnabled);
        }
        originalRecommendedVideo = Replace(video, @selector(recommendedVideoSettingsForAssetWriterWithOutputFileType:), (IMP)RecommendedVideo);
        originalRecommendedVideoForCodec = Replace(video, @selector(recommendedVideoSettingsForVideoCodecType:assetWriterOutputFileType:),
                                                   (IMP)RecommendedVideoForCodec);
        originalWriterCodecs = Replace(video, @selector(availableVideoCodecTypesForAssetWriterWithOutputFileType:), (IMP)WriterCodecs);
        originalRecommendedSound = Replace(AVCaptureAudioDataOutput.class, @selector(recommendedAudioSettingsForAssetWriterWithOutputFileType:),
                                           (IMP)RecommendedSound);
        Class metadata = AVCaptureMetadataOutput.class;
        originalAvailableTypes = Replace(metadata, @selector(availableMetadataObjectTypes), (IMP)AvailableTypes);
        originalSetTypes = Replace(metadata, @selector(setMetadataObjectTypes:), (IMP)SetTypes);
        originalTypes = Replace(metadata, @selector(metadataObjectTypes), (IMP)Types);
        Class photo = AVCapturePhotoOutput.class;
        originalCapture = Replace(photo, @selector(capturePhotoWithSettings:delegate:), (IMP)Capture);
        originalCodecs = Replace(photo, @selector(availablePhotoCodecTypes), (IMP)Codecs);
        originalFileTypes = Replace(photo, @selector(availablePhotoFileTypes), (IMP)FileTypes);
        originalFlashModes = Replace(photo, @selector(supportedFlashModes), (IMP)FlashModes);
        originalPhotoPixelFormats = Replace(photo, @selector(availablePhotoPixelFormatTypes), (IMP)PhotoPixelFormats);
        originalMaxBracket = Replace(photo, @selector(maxBracketedCapturePhotoCount), (IMP)MaxBracketCount);
        originalSetMaxPhotoDimensions = Replace(photo, @selector(setMaxPhotoDimensions:), (IMP)SetMaxPhotoDimensions);
        originalMaxPhotoDimensions = Replace(photo, @selector(maxPhotoDimensions), (IMP)MaxPhotoDimensions);
        originalLiveSupported = Replace(photo, @selector(isLivePhotoCaptureSupported), (IMP)LiveCaptureSupported);
        originalLiveEnabled = Replace(photo, @selector(isLivePhotoCaptureEnabled), (IMP)LiveCaptureEnabled);
        originalSetLiveEnabled = Replace(photo, @selector(setLivePhotoCaptureEnabled:), (IMP)SetLiveCaptureEnabled);
        originalLiveSuspended = Replace(photo, @selector(isLivePhotoCaptureSuspended), (IMP)LiveCaptureSuspended);
        originalSetLiveSuspended = Replace(photo, @selector(setLivePhotoCaptureSuspended:), (IMP)SetLiveCaptureSuspended);
        originalLiveTrimming = Replace(photo, @selector(isLivePhotoAutoTrimmingEnabled), (IMP)LiveTrimming);
        originalSetLiveTrimming = Replace(photo, @selector(setLivePhotoAutoTrimmingEnabled:), (IMP)SetLiveTrimming);
        originalLiveCodecs = Replace(photo, @selector(availableLivePhotoVideoCodecTypes), (IMP)LiveCodecs);
        Class movie = AVCaptureMovieFileOutput.class;
        originalStartRecording = Replace(movie, @selector(startRecordingToOutputFileURL:recordingDelegate:), (IMP)StartRecording);
        originalStopRecording = Replace(movie, @selector(stopRecording), (IMP)StopRecording);
        originalIsRecording = Replace(movie, @selector(isRecording), (IMP)IsRecording);
        originalOutputFileURL = Replace(movie, @selector(outputFileURL), (IMP)OutputFileURL);
        originalRecordedDuration = Replace(movie, @selector(recordedDuration), (IMP)RecordedDuration);
        originalRecordedFileSize = Replace(movie, @selector(recordedFileSize), (IMP)RecordedFileSize);
        if ([movie instancesRespondToSelector:@selector(pauseRecording)]) {
            originalPauseRecording = Replace(movie, @selector(pauseRecording), (IMP)PauseRecording);
            originalResumeRecording = Replace(movie, @selector(resumeRecording), (IMP)ResumeRecording);
            originalIsRecordingPaused = Replace(movie, @selector(isRecordingPaused), (IMP)IsRecordingPaused);
        }
        originalMovieCodecs = Replace(movie, @selector(availableVideoCodecTypes), (IMP)AvailableMovieCodecs);
        originalMovieSettings = Replace(movie, @selector(outputSettingsForConnection:), (IMP)MovieSettings);
        originalSetMovieSettings = Replace(movie, @selector(setOutputSettings:forConnection:), (IMP)SetMovieSettings);
        originalMovieSettingsKeys = Replace(movie, @selector(supportedOutputSettingsKeysForConnection:), (IMP)MovieSettingsKeys);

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
