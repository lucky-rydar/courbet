//! Draw rectangles with Vulkan into an image in memory and hand the pixels back.
//! There is no window and no display mode setting here.

use std::{ffi::CStr, io::Cursor, mem, slice};

use ash::{util::read_spv, vk};

use super::text::Atlas;

const FORMAT: vk::Format = vk::Format::B8G8R8A8_UNORM; // what the framebuffer expects
const MAX_QUADS: usize = 4096;

#[repr(C)]
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct Quad {
    pub rect: [f32; 4],
    pub uv: [f32; 4],
    pub color: [f32; 4],
}

#[repr(C)]
#[derive(Clone, Copy)]
struct Instance {
    quad: Quad,
    screen: [f32; 4],
}

struct Buffer {
    handle: vk::Buffer,
    memory: vk::DeviceMemory,
    mapped: *mut u8,
}

/// Everything lives as long as the program, so one Drop for the device is enough:
/// the driver releases the rest when the process ends.
pub struct Gpu {
    _entry: ash::Entry,
    instance: ash::Instance,
    device: ash::Device,
    pub name: String,
    queue: vk::Queue,
    commands: vk::CommandBuffer,
    fence: vk::Fence,
    render_pass: vk::RenderPass,
    framebuffer: vk::Framebuffer,
    image: vk::Image,
    pipeline: vk::Pipeline,
    pipeline_layout: vk::PipelineLayout,
    descriptors: vk::DescriptorSet,
    quads: Buffer,
    pixels: Buffer,
    size: (u32, u32),
    screen: [f32; 4],
}

type Result<T> = std::result::Result<T, String>;

fn fail<E: std::fmt::Display>(what: &'static str) -> impl FnOnce(E) -> String {
    move |e| format!("{what}: {e}")
}

fn memory_type(
    properties: &vk::PhysicalDeviceMemoryProperties,
    allowed: u32,
    wanted: &[vk::MemoryPropertyFlags],
) -> Result<u32> {
    wanted
        .iter()
        .find_map(|flags| {
            (0..properties.memory_type_count).find(|i| {
                allowed & (1 << i) != 0 && properties.memory_types[*i as usize].property_flags.contains(*flags)
            })
        })
        .ok_or_else(|| "no suitable GPU memory".to_string())
}

const HOST: vk::MemoryPropertyFlags = vk::MemoryPropertyFlags::from_raw(
    vk::MemoryPropertyFlags::HOST_VISIBLE.as_raw() | vk::MemoryPropertyFlags::HOST_COHERENT.as_raw(),
);

unsafe fn buffer(
    device: &ash::Device,
    properties: &vk::PhysicalDeviceMemoryProperties,
    size: usize,
    usage: vk::BufferUsageFlags,
    wanted: &[vk::MemoryPropertyFlags],
) -> Result<Buffer> {
    let info = vk::BufferCreateInfo::default().size(size as u64).usage(usage);
    let handle = device.create_buffer(&info, None).map_err(fail("create a buffer"))?;
    let needs = device.get_buffer_memory_requirements(handle);
    let allocate = vk::MemoryAllocateInfo::default()
        .allocation_size(needs.size)
        .memory_type_index(memory_type(properties, needs.memory_type_bits, wanted)?);
    let memory = device.allocate_memory(&allocate, None).map_err(fail("allocate memory"))?;
    device.bind_buffer_memory(handle, memory, 0).map_err(fail("bind a buffer"))?;
    let mapped = device
        .map_memory(memory, 0, vk::WHOLE_SIZE, vk::MemoryMapFlags::empty())
        .map_err(fail("map memory"))?;
    Ok(Buffer { handle, memory, mapped: mapped.cast() })
}

unsafe fn image(
    device: &ash::Device,
    properties: &vk::PhysicalDeviceMemoryProperties,
    format: vk::Format,
    size: (u32, u32),
    usage: vk::ImageUsageFlags,
) -> Result<(vk::Image, vk::ImageView)> {
    let info = vk::ImageCreateInfo::default()
        .image_type(vk::ImageType::TYPE_2D)
        .format(format)
        .extent(vk::Extent3D { width: size.0, height: size.1, depth: 1 })
        .mip_levels(1)
        .array_layers(1)
        .samples(vk::SampleCountFlags::TYPE_1)
        .usage(usage);
    let image = device.create_image(&info, None).map_err(fail("create an image"))?;
    let needs = device.get_image_memory_requirements(image);
    let allocate = vk::MemoryAllocateInfo::default()
        .allocation_size(needs.size)
        .memory_type_index(memory_type(
            properties,
            needs.memory_type_bits,
            &[vk::MemoryPropertyFlags::DEVICE_LOCAL, vk::MemoryPropertyFlags::empty()],
        )?);
    let memory = device.allocate_memory(&allocate, None).map_err(fail("allocate image memory"))?;
    device.bind_image_memory(image, memory, 0).map_err(fail("bind an image"))?;
    let view = vk::ImageViewCreateInfo::default()
        .image(image)
        .view_type(vk::ImageViewType::TYPE_2D)
        .format(format)
        .subresource_range(whole_image());
    let view = device.create_image_view(&view, None).map_err(fail("create an image view"))?;
    Ok((image, view))
}

fn whole_image() -> vk::ImageSubresourceRange {
    vk::ImageSubresourceRange::default()
        .aspect_mask(vk::ImageAspectFlags::COLOR)
        .level_count(1)
        .layer_count(1)
}

fn copy_region(size: (u32, u32)) -> vk::BufferImageCopy {
    vk::BufferImageCopy::default()
        .image_subresource(
            vk::ImageSubresourceLayers::default()
                .aspect_mask(vk::ImageAspectFlags::COLOR)
                .layer_count(1),
        )
        .image_extent(vk::Extent3D { width: size.0, height: size.1, depth: 1 })
}

#[allow(clippy::too_many_arguments)]
unsafe fn transition(
    device: &ash::Device,
    commands: vk::CommandBuffer,
    image: vk::Image,
    from: vk::ImageLayout,
    to: vk::ImageLayout,
    wait: (vk::PipelineStageFlags, vk::AccessFlags),
    then: (vk::PipelineStageFlags, vk::AccessFlags),
) {
    let barrier = vk::ImageMemoryBarrier::default()
        .image(image)
        .old_layout(from)
        .new_layout(to)
        .src_access_mask(wait.1)
        .dst_access_mask(then.1)
        .src_queue_family_index(vk::QUEUE_FAMILY_IGNORED)
        .dst_queue_family_index(vk::QUEUE_FAMILY_IGNORED)
        .subresource_range(whole_image());
    device.cmd_pipeline_barrier(commands, wait.0, then.0, vk::DependencyFlags::empty(), &[], &[], &[barrier]);
}

/// Record, run and wait. A stuck GPU becomes an error instead of a hang.
unsafe fn submit(
    device: &ash::Device,
    queue: vk::Queue,
    commands: vk::CommandBuffer,
    fence: vk::Fence,
    record: impl FnOnce(vk::CommandBuffer),
) -> Result<()> {
    let begin = vk::CommandBufferBeginInfo::default();
    device.begin_command_buffer(commands, &begin).map_err(fail("begin commands"))?;
    record(commands);
    device.end_command_buffer(commands).map_err(fail("end commands"))?;
    device.reset_fences(&[fence]).map_err(fail("reset the fence"))?;
    let buffers = [commands];
    let work = vk::SubmitInfo::default().command_buffers(&buffers);
    device.queue_submit(queue, &[work], fence).map_err(fail("submit"))?;
    device.wait_for_fences(&[fence], true, 2_000_000_000).map_err(fail("wait for the GPU"))
}

impl Gpu {
    /// `size` is the image in memory; `screen` is the picture as it is read, which is
    /// the same turned a quarter when `sideways`. A software renderer is only
    /// accepted with `allow_cpu`.
    pub fn new(size: (u32, u32), sideways: bool, atlas: &Atlas, allow_cpu: bool) -> Result<Self> {
        unsafe { Self::create(size, sideways, atlas, allow_cpu) }
    }

    unsafe fn create(size: (u32, u32), sideways: bool, atlas: &Atlas, allow_cpu: bool) -> Result<Self> {
        let entry = ash::Entry::load().map_err(fail("load Vulkan"))?;
        let app = vk::ApplicationInfo::default().application_name(c"glance").api_version(vk::API_VERSION_1_0);
        let info = vk::InstanceCreateInfo::default().application_info(&app);
        let instance = entry.create_instance(&info, None).map_err(fail("create a Vulkan instance"))?;

        let physical = instance
            .enumerate_physical_devices()
            .map_err(fail("list GPUs"))?
            .into_iter()
            .map(|d| (d, instance.get_physical_device_properties(d)))
            .filter(|(_, p)| allow_cpu || p.device_type != vk::PhysicalDeviceType::CPU)
            .min_by_key(|(_, p)| p.device_type == vk::PhysicalDeviceType::CPU)
            .ok_or("no GPU with Vulkan")?;
        let (physical, about) = physical;
        let name = CStr::from_ptr(about.device_name.as_ptr()).to_string_lossy().into_owned();

        let family = instance
            .get_physical_device_queue_family_properties(physical)
            .iter()
            .position(|f| f.queue_flags.contains(vk::QueueFlags::GRAPHICS))
            .ok_or("the GPU cannot draw")? as u32;
        let priorities = [1.0];
        let queues = [vk::DeviceQueueCreateInfo::default().queue_family_index(family).queue_priorities(&priorities)];
        let info = vk::DeviceCreateInfo::default().queue_create_infos(&queues);
        let device = instance.create_device(physical, &info, None).map_err(fail("open the GPU"))?;
        let queue = device.get_device_queue(family, 0);
        let memory = instance.get_physical_device_memory_properties(physical);

        let info = vk::CommandPoolCreateInfo::default()
            .queue_family_index(family)
            .flags(vk::CommandPoolCreateFlags::RESET_COMMAND_BUFFER);
        let pool = device.create_command_pool(&info, None).map_err(fail("create a command pool"))?;
        let info = vk::CommandBufferAllocateInfo::default().command_pool(pool).command_buffer_count(1);
        let commands = device.allocate_command_buffers(&info).map_err(fail("create commands"))?[0];
        let fence = device.create_fence(&vk::FenceCreateInfo::default(), None).map_err(fail("create a fence"))?;

        // the picture
        let (image_handle, view) = image(
            &device,
            &memory,
            FORMAT,
            size,
            vk::ImageUsageFlags::COLOR_ATTACHMENT | vk::ImageUsageFlags::TRANSFER_SRC,
        )?;
        let attachments = [vk::AttachmentDescription::default()
            .format(FORMAT)
            .samples(vk::SampleCountFlags::TYPE_1)
            .load_op(vk::AttachmentLoadOp::CLEAR)
            .store_op(vk::AttachmentStoreOp::STORE)
            .stencil_load_op(vk::AttachmentLoadOp::DONT_CARE)
            .stencil_store_op(vk::AttachmentStoreOp::DONT_CARE)
            .initial_layout(vk::ImageLayout::UNDEFINED)
            .final_layout(vk::ImageLayout::TRANSFER_SRC_OPTIMAL)];
        let colors = [vk::AttachmentReference::default().layout(vk::ImageLayout::COLOR_ATTACHMENT_OPTIMAL)];
        let subpasses = [vk::SubpassDescription::default()
            .pipeline_bind_point(vk::PipelineBindPoint::GRAPHICS)
            .color_attachments(&colors)];
        let dependencies = [vk::SubpassDependency::default()
            .src_subpass(0)
            .dst_subpass(vk::SUBPASS_EXTERNAL)
            .src_stage_mask(vk::PipelineStageFlags::COLOR_ATTACHMENT_OUTPUT)
            .src_access_mask(vk::AccessFlags::COLOR_ATTACHMENT_WRITE)
            .dst_stage_mask(vk::PipelineStageFlags::TRANSFER)
            .dst_access_mask(vk::AccessFlags::TRANSFER_READ)];
        let info = vk::RenderPassCreateInfo::default()
            .attachments(&attachments)
            .subpasses(&subpasses)
            .dependencies(&dependencies);
        let render_pass = device.create_render_pass(&info, None).map_err(fail("create a render pass"))?;
        let views = [view];
        let info = vk::FramebufferCreateInfo::default()
            .render_pass(render_pass)
            .attachments(&views)
            .width(size.0)
            .height(size.1)
            .layers(1);
        let framebuffer = device.create_framebuffer(&info, None).map_err(fail("create a framebuffer"))?;

        // the glyphs
        let atlas_size = (atlas.width, atlas.height);
        let (glyphs, glyphs_view) = image(
            &device,
            &memory,
            vk::Format::R8_UNORM,
            atlas_size,
            vk::ImageUsageFlags::SAMPLED | vk::ImageUsageFlags::TRANSFER_DST,
        )?;
        let staging = buffer(&device, &memory, atlas.pixels.len(), vk::BufferUsageFlags::TRANSFER_SRC, &[HOST])?;
        staging.mapped.copy_from_nonoverlapping(atlas.pixels.as_ptr(), atlas.pixels.len());
        submit(&device, queue, commands, fence, |commands| {
            transition(
                &device,
                commands,
                glyphs,
                vk::ImageLayout::UNDEFINED,
                vk::ImageLayout::TRANSFER_DST_OPTIMAL,
                (vk::PipelineStageFlags::TOP_OF_PIPE, vk::AccessFlags::empty()),
                (vk::PipelineStageFlags::TRANSFER, vk::AccessFlags::TRANSFER_WRITE),
            );
            device.cmd_copy_buffer_to_image(
                commands,
                staging.handle,
                glyphs,
                vk::ImageLayout::TRANSFER_DST_OPTIMAL,
                &[copy_region(atlas_size)],
            );
            transition(
                &device,
                commands,
                glyphs,
                vk::ImageLayout::TRANSFER_DST_OPTIMAL,
                vk::ImageLayout::SHADER_READ_ONLY_OPTIMAL,
                (vk::PipelineStageFlags::TRANSFER, vk::AccessFlags::TRANSFER_WRITE),
                (vk::PipelineStageFlags::FRAGMENT_SHADER, vk::AccessFlags::SHADER_READ),
            );
        })?;
        device.destroy_buffer(staging.handle, None);
        device.free_memory(staging.memory, None);

        let bindings = [vk::DescriptorSetLayoutBinding::default()
            .descriptor_type(vk::DescriptorType::SAMPLED_IMAGE)
            .descriptor_count(1)
            .stage_flags(vk::ShaderStageFlags::FRAGMENT)];
        let info = vk::DescriptorSetLayoutCreateInfo::default().bindings(&bindings);
        let set_layout = device.create_descriptor_set_layout(&info, None).map_err(fail("describe the atlas"))?;
        let sizes = [vk::DescriptorPoolSize::default().ty(vk::DescriptorType::SAMPLED_IMAGE).descriptor_count(1)];
        let info = vk::DescriptorPoolCreateInfo::default().max_sets(1).pool_sizes(&sizes);
        let descriptor_pool = device.create_descriptor_pool(&info, None).map_err(fail("create descriptors"))?;
        let set_layouts = [set_layout];
        let info = vk::DescriptorSetAllocateInfo::default()
            .descriptor_pool(descriptor_pool)
            .set_layouts(&set_layouts);
        let descriptors = device.allocate_descriptor_sets(&info).map_err(fail("allocate descriptors"))?[0];
        let images = [vk::DescriptorImageInfo::default()
            .image_view(glyphs_view)
            .image_layout(vk::ImageLayout::SHADER_READ_ONLY_OPTIMAL)];
        let write = vk::WriteDescriptorSet::default()
            .dst_set(descriptors)
            .descriptor_type(vk::DescriptorType::SAMPLED_IMAGE)
            .image_info(&images);
        device.update_descriptor_sets(&[write], &[]);

        let info = vk::PipelineLayoutCreateInfo::default().set_layouts(&set_layouts);
        let pipeline_layout = device.create_pipeline_layout(&info, None).map_err(fail("create a pipeline layout"))?;
        let pipeline = Self::pipeline(&device, pipeline_layout, render_pass, size)?;

        let quads = buffer(
            &device,
            &memory,
            MAX_QUADS * mem::size_of::<Instance>(),
            vk::BufferUsageFlags::VERTEX_BUFFER,
            &[HOST],
        )?;
        let pixels = buffer(
            &device,
            &memory,
            (size.0 * size.1 * 4) as usize,
            vk::BufferUsageFlags::TRANSFER_DST,
            // reading uncached memory back is slow, so prefer cached
            &[HOST | vk::MemoryPropertyFlags::HOST_CACHED, HOST],
        )?;

        let turned = if sideways { (size.1, size.0) } else { size };
        Ok(Gpu {
            _entry: entry,
            instance,
            device,
            name,
            queue,
            commands,
            fence,
            render_pass,
            framebuffer,
            image: image_handle,
            pipeline,
            pipeline_layout,
            descriptors,
            quads,
            pixels,
            size,
            screen: [turned.0 as f32, turned.1 as f32, if sideways { 1.0 } else { 0.0 }, 0.0],
        })
    }

    unsafe fn pipeline(
        device: &ash::Device,
        layout: vk::PipelineLayout,
        render_pass: vk::RenderPass,
        size: (u32, u32),
    ) -> Result<vk::Pipeline> {
        let spirv = include_bytes!(concat!(env!("OUT_DIR"), "/quad.spv"));
        let code = read_spv(&mut Cursor::new(spirv)).map_err(fail("read the shader"))?;
        let info = vk::ShaderModuleCreateInfo::default().code(&code);
        let shader = device.create_shader_module(&info, None).map_err(fail("load the shader"))?;
        let stages = [
            vk::PipelineShaderStageCreateInfo::default()
                .stage(vk::ShaderStageFlags::VERTEX)
                .module(shader)
                .name(c"vertex"),
            vk::PipelineShaderStageCreateInfo::default()
                .stage(vk::ShaderStageFlags::FRAGMENT)
                .module(shader)
                .name(c"fragment"),
        ];
        let bindings = [vk::VertexInputBindingDescription::default()
            .stride(mem::size_of::<Instance>() as u32)
            .input_rate(vk::VertexInputRate::INSTANCE)];
        let attributes: Vec<_> = (0..4)
            .map(|location| {
                vk::VertexInputAttributeDescription::default()
                    .location(location)
                    .format(vk::Format::R32G32B32A32_SFLOAT)
                    .offset(location * 16)
            })
            .collect();
        let input = vk::PipelineVertexInputStateCreateInfo::default()
            .vertex_binding_descriptions(&bindings)
            .vertex_attribute_descriptions(&attributes);
        let assembly = vk::PipelineInputAssemblyStateCreateInfo::default()
            .topology(vk::PrimitiveTopology::TRIANGLE_LIST);
        let viewports = [vk::Viewport {
            width: size.0 as f32,
            height: size.1 as f32,
            max_depth: 1.0,
            ..Default::default()
        }];
        let scissors = [vk::Rect2D::default().extent(vk::Extent2D { width: size.0, height: size.1 })];
        let viewport = vk::PipelineViewportStateCreateInfo::default().viewports(&viewports).scissors(&scissors);
        let raster = vk::PipelineRasterizationStateCreateInfo::default()
            .polygon_mode(vk::PolygonMode::FILL)
            .cull_mode(vk::CullModeFlags::NONE)
            .line_width(1.0);
        let samples = vk::PipelineMultisampleStateCreateInfo::default()
            .rasterization_samples(vk::SampleCountFlags::TYPE_1);
        let blends = [vk::PipelineColorBlendAttachmentState::default()
            .blend_enable(true)
            .src_color_blend_factor(vk::BlendFactor::SRC_ALPHA)
            .dst_color_blend_factor(vk::BlendFactor::ONE_MINUS_SRC_ALPHA)
            .src_alpha_blend_factor(vk::BlendFactor::ONE)
            .dst_alpha_blend_factor(vk::BlendFactor::ONE_MINUS_SRC_ALPHA)
            .color_write_mask(vk::ColorComponentFlags::RGBA)];
        let blend = vk::PipelineColorBlendStateCreateInfo::default().attachments(&blends);
        let info = vk::GraphicsPipelineCreateInfo::default()
            .stages(&stages)
            .vertex_input_state(&input)
            .input_assembly_state(&assembly)
            .viewport_state(&viewport)
            .rasterization_state(&raster)
            .multisample_state(&samples)
            .color_blend_state(&blend)
            .layout(layout)
            .render_pass(render_pass);
        let pipelines = device
            .create_graphics_pipelines(vk::PipelineCache::null(), &[info], None)
            .map_err(|(_, e)| format!("create the pipeline: {e}"))?;
        device.destroy_shader_module(shader, None);
        Ok(pipelines[0])
    }

    /// The picture as tightly packed BGRA rows of the image in memory.
    pub fn render(&mut self, quads: &[Quad], background: [f32; 3]) -> Result<&[u8]> {
        let count = quads.len().min(MAX_QUADS);
        unsafe {
            let instances = slice::from_raw_parts_mut(self.quads.mapped.cast::<Instance>(), count);
            for (instance, quad) in instances.iter_mut().zip(quads) {
                *instance = Instance { quad: *quad, screen: self.screen };
            }
            let device = &self.device;
            submit(device, self.queue, self.commands, self.fence, |commands| {
                let [r, g, b] = background;
                let clear = [vk::ClearValue { color: vk::ClearColorValue { float32: [r, g, b, 1.0] } }];
                let begin = vk::RenderPassBeginInfo::default()
                    .render_pass(self.render_pass)
                    .framebuffer(self.framebuffer)
                    .render_area(vk::Rect2D::default().extent(vk::Extent2D { width: self.size.0, height: self.size.1 }))
                    .clear_values(&clear);
                device.cmd_begin_render_pass(commands, &begin, vk::SubpassContents::INLINE);
                device.cmd_bind_pipeline(commands, vk::PipelineBindPoint::GRAPHICS, self.pipeline);
                device.cmd_bind_descriptor_sets(
                    commands,
                    vk::PipelineBindPoint::GRAPHICS,
                    self.pipeline_layout,
                    0,
                    &[self.descriptors],
                    &[],
                );
                device.cmd_bind_vertex_buffers(commands, 0, &[self.quads.handle], &[0]);
                device.cmd_draw(commands, 6, count as u32, 0, 0);
                device.cmd_end_render_pass(commands);
                device.cmd_copy_image_to_buffer(
                    commands,
                    self.image,
                    vk::ImageLayout::TRANSFER_SRC_OPTIMAL,
                    self.pixels.handle,
                    &[copy_region(self.size)],
                );
                let barrier = vk::MemoryBarrier::default()
                    .src_access_mask(vk::AccessFlags::TRANSFER_WRITE)
                    .dst_access_mask(vk::AccessFlags::HOST_READ);
                device.cmd_pipeline_barrier(
                    commands,
                    vk::PipelineStageFlags::TRANSFER,
                    vk::PipelineStageFlags::HOST,
                    vk::DependencyFlags::empty(),
                    &[barrier],
                    &[],
                    &[],
                );
            })?;
            Ok(slice::from_raw_parts(self.pixels.mapped, (self.size.0 * self.size.1 * 4) as usize))
        }
    }
}

impl Drop for Gpu {
    fn drop(&mut self) {
        unsafe {
            let _ = self.device.device_wait_idle();
            self.device.destroy_device(None);
            self.instance.destroy_instance(None);
        }
    }
}
