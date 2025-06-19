"""
Vital VoiceMaster Worker Manager
Manages multiple worker instances for voice operations
"""

import asyncio
import logging
import json
import uuid
from typing import Dict, List, Optional, Any, Set
import aioredis
from datetime import datetime
import subprocess
import sys
import os
from pathlib import Path
import random
from collections import defaultdict

# Custom exception for operation timeouts
class OperationTimeoutError(Exception):
    """Raised when an operation times out"""
    pass

class WorkerManager:
    def __init__(self, redis_url: str, worker_tokens: List[str]):
        if not worker_tokens:
            raise ValueError("No worker tokens provided")
            
        self.redis_url = redis_url
        self.worker_tokens = worker_tokens
        self.redis: Optional[aioredis.Redis] = None
        self.worker_processes: Dict[int, subprocess.Popen] = {}
        self.worker_status: Dict[int, Dict[str, Any]] = {}
        self.guild_assignments: Dict[int, Set[int]] = defaultdict(set)  # guild_id -> set of worker_ids
        self.logger = logging.getLogger('voicemaster_manager')
        
    async def start(self):
        """Start the worker manager and initialize Redis connection"""
        self.redis = aioredis.from_url(
            self.redis_url,
            encoding='utf-8',
            decode_responses=True
        )
        
        # Clear existing worker status
        await self.redis.delete('voicemaster:workers')
        
        # Start worker processes
        for i, token in enumerate(self.worker_tokens):
            self.start_worker(i, token)
            
        # Start monitoring tasks
        asyncio.create_task(self.monitor_workers())
        asyncio.create_task(self.balance_workers())
            
    def start_worker(self, worker_id: int, token: str):
        """Start a new worker process"""
        worker_script = Path(__file__).parent / 'worker.py'
        
        process = subprocess.Popen([
            sys.executable,
            str(worker_script),
            '--token', token,
            '--redis-url', self.redis_url,
            '--worker-id', str(worker_id)
        ])
        
        self.worker_processes[worker_id] = process
        self.worker_status[worker_id] = {
            'started_at': datetime.utcnow().isoformat(),
            'guilds': 0,
            'operations': 0,
            'last_heartbeat': datetime.utcnow().isoformat()
        }
        
        self.logger.info(f'Started worker {worker_id}')
        
    async def monitor_workers(self):
        """Monitor worker processes and restart if needed"""
        while True:
            try:
                # Update worker status from Redis
                for worker_id in self.worker_processes:
                    status = await self.redis.hgetall(f'voicemaster:worker:{worker_id}')
                    if status:
                        self.worker_status[worker_id].update(status)
                
                # Check for dead workers
                for worker_id, process in list(self.worker_processes.items()):
                    if process.poll() is not None:
                        # Worker has died, restart it
                        self.logger.warning(f'Worker {worker_id} died, restarting...')
                        self.start_worker(worker_id, self.worker_tokens[worker_id])
                        
                        # Clear guild assignments for this worker
                        for guild_workers in self.guild_assignments.values():
                            guild_workers.discard(worker_id)
                
                await asyncio.sleep(5)
            except Exception as e:
                self.logger.error(f'Error in monitor_workers: {e}')
                await asyncio.sleep(1)
            
    async def balance_workers(self):
        """Balance guild assignments across workers"""
        while True:
            try:
                # Get current guild assignments from Redis
                guild_data = await self.redis.hgetall('voicemaster:guild_assignments')
                
                # Convert to internal format
                self.guild_assignments.clear()
                for guild_id, worker_ids in guild_data.items():
                    self.guild_assignments[int(guild_id)] = {int(w) for w in json.loads(worker_ids)}
                
                # Calculate worker loads
                worker_loads = defaultdict(int)
                for guild_workers in self.guild_assignments.values():
                    for worker_id in guild_workers:
                        worker_loads[worker_id] += 1
                
                # Balance overloaded workers
                max_guilds_per_worker = max(1, len(self.guild_assignments) // len(self.worker_processes))
                for worker_id, load in worker_loads.items():
                    if load > max_guilds_per_worker + 1:  # Allow some imbalance
                        # Find guilds to reassign
                        guilds_to_move = [
                            guild_id for guild_id, workers in self.guild_assignments.items()
                            if worker_id in workers
                        ][:load - max_guilds_per_worker]
                        
                        # Find least loaded workers
                        available_workers = sorted(
                            self.worker_processes.keys(),
                            key=lambda w: worker_loads[w]
                        )
                        
                        # Reassign guilds
                        for guild_id in guilds_to_move:
                            new_worker = available_workers[0]
                            self.guild_assignments[guild_id].add(new_worker)
                            worker_loads[new_worker] += 1
                            
                            # Update Redis
                            await self.redis.hset(
                                'voicemaster:guild_assignments',
                                guild_id,
                                json.dumps(list(self.guild_assignments[guild_id]))
                            )
                
                await asyncio.sleep(30)  # Check every 30 seconds
            except Exception as e:
                self.logger.error(f'Error in balance_workers: {e}')
                await asyncio.sleep(5)
            
    async def get_worker_for_guild(self, guild_id: int) -> int:
        """Get or assign workers for a guild"""
        # Check existing assignment
        if guild_id in self.guild_assignments:
            workers = self.guild_assignments[guild_id]
            # Return a random worker from the assigned set
            return random.choice(list(workers))
        
        # Assign new workers for this guild
        num_workers = min(3, len(self.worker_processes))  # Assign up to 3 workers per guild
        available_workers = sorted(
            self.worker_processes.keys(),
            key=lambda w: len([g for g in self.guild_assignments if w in self.guild_assignments[g]])
        )
        
        assigned_workers = set(available_workers[:num_workers])
        self.guild_assignments[guild_id] = assigned_workers
        
        # Store in Redis
        await self.redis.hset(
            'voicemaster:guild_assignments',
            guild_id,
            json.dumps(list(assigned_workers))
        )
        
        return random.choice(list(assigned_workers))
            
    async def submit_operation(self, operation_type: str, data: Dict[str, Any]) -> str:
        """Submit an operation to be processed by workers"""
        op_id = str(uuid.uuid4())
        guild_id = data['guild_id']
        
        # Get worker for this guild
        worker_id = await self.get_worker_for_guild(guild_id)
        
        # Add operation metadata
        data.update({
            'op_id': op_id,
            'type': operation_type,
            'status': 'pending',
            'worker_id': worker_id,
            'created_at': datetime.utcnow().isoformat()
        })
        
        # Store operation data
        await self.redis.json().set(f'voicemaster:op:{op_id}', '.', data)
        
        # Add to worker's operation queue
        await self.redis.rpush(f'voicemaster:worker:{worker_id}:operations', op_id)
        
        return op_id
        
    async def wait_for_operation(self, op_id: str, timeout: float = 30.0) -> Dict[str, Any]:
        """Wait for an operation to complete"""
        start_time = datetime.utcnow()
        
        while True:
            data = await self.redis.json().get(f'voicemaster:op:{op_id}')
            if not data:
                raise ValueError(f'Operation {op_id} not found')
                
            if data.get('status') in ('completed', 'failed'):
                # Clean up operation data after a delay
                asyncio.create_task(self._cleanup_operation(op_id))
                return data
                
            if (datetime.utcnow() - start_time).total_seconds() > timeout:
                # Mark as failed and clean up
                data['status'] = 'failed'
                data['error'] = 'Operation timed out'
                await self.redis.json().set(f'voicemaster:op:{op_id}', '.', data)
                asyncio.create_task(self._cleanup_operation(op_id))
                return data
                
            await asyncio.sleep(0.5)
            
    async def _cleanup_operation(self, op_id: str):
        """Clean up operation data after a delay"""
        await asyncio.sleep(300)  # Keep data for 5 minutes
        await self.redis.delete(f'voicemaster:op:{op_id}')
        
    async def create_channel(self, guild_id: int, category_id: int, **kwargs) -> Dict[str, Any]:
        """Create a new voice channel using a worker"""
        data = {
            'guild_id': guild_id,
            'category_id': category_id,
            **kwargs
        }
        
        op_id = await self.submit_operation('create_channel', data)
        return await self.wait_for_operation(op_id)
        
    async def delete_channel(self, guild_id: int, channel_id: int) -> Dict[str, Any]:
        """Delete a voice channel using a worker"""
        data = {
            'guild_id': guild_id,
            'channel_id': channel_id
        }
        
        op_id = await self.submit_operation('delete_channel', data)
        return await self.wait_for_operation(op_id)
        
    async def move_member(self, guild_id: int, member_id: int, channel_id: int) -> Dict[str, Any]:
        """Move a member to a voice channel using a worker"""
        data = {
            'guild_id': guild_id,
            'member_id': member_id,
            'channel_id': channel_id
        }
        
        op_id = await self.submit_operation('move_member', data)
        return await self.wait_for_operation(op_id)
        
    async def mass_move(self, guild_id: int, member_ids: List[int], channel_id: int) -> Dict[str, Any]:
        """Move multiple members to a voice channel using a worker"""
        data = {
            'guild_id': guild_id,
            'member_ids': member_ids,
            'channel_id': channel_id
        }
        
        op_id = await self.submit_operation('mass_move', data)
        return await self.wait_for_operation(op_id)
        
    def shutdown(self):
        """Shutdown all worker processes"""
        for process in self.worker_processes.values():
            process.terminate()
        
        for process in self.worker_processes.values():
            process.wait()
            
        self.worker_processes.clear()
        self.worker_status.clear()
        self.guild_assignments.clear() 