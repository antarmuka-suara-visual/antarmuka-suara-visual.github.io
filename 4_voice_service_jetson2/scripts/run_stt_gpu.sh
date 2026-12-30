cd ~/robot_pemandu/suara && . .venv_stt/bin/activate
D=$(dirname $(find $PWD/.venv_stt -name "libcudss.so.0" | head -1))
export LD_LIBRARY_PATH=$D:/usr/local/cuda/lib64:${LD_LIBRARY_PATH:-}
export HF_HUB_DISABLE_PROGRESS_BARS=1 TOKENIZERS_PARALLELISM=false
python uji/stt_bench_gpu.py > ~/robot_pemandu/log/stt_bench_gpu.log 2>&1
echo selesai > ~/robot_pemandu/log/stt_gpu_selesai
