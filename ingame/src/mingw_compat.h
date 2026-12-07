// MinGW-w64's d3d12.h lacks a typedef that Dear ImGui's DX12 backend uses.
// Only force-included in MinGW builds; MSVC's Windows SDK already has it.
#pragma once
#include <windows.h>
#include <d3d12.h>
typedef HRESULT(WINAPI* PFN_D3D12_SERIALIZE_ROOT_SIGNATURE)(const D3D12_ROOT_SIGNATURE_DESC*, D3D_ROOT_SIGNATURE_VERSION,
                                                            ID3DBlob**, ID3DBlob**);
