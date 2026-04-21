"""
Consistent Hashing
==================
Distributes URL storage evenly across multiple DB nodes.

Why consistent hashing?
  Normal modulo hashing: node = hash(key) % num_nodes
    Problem: Adding/removing a node reshuffles ~all keys = massive DB migration

  Consistent hashing: Adding/removing a node only moves ~K/N keys
    (K = total keys, N = number of nodes)
    This is how DynamoDB, Cassandra, and Discord's infrastructure work.

How it works:
  1. Hash each node to multiple positions on a virtual ring (0 to 2^32)
  2. To find which node stores a key: hash the key, walk clockwise
     on the ring until you hit a node
  3. Virtual nodes (vnodes) ensure even distribution even with
     few physical nodes

This is a standard FAANG system design interview concept.
"""

import hashlib
from bisect import bisect_right, insort


class ConsistentHashRing:
    def __init__(self, virtual_nodes: int = 150):
        """
        Args:
            virtual_nodes: Number of virtual points per physical node.
                           More vnodes = better distribution but more memory.
                           150 is a common production value (used by Cassandra).
        """
        self.virtual_nodes = virtual_nodes
        self.ring: list = []               # Sorted list of hash positions
        self.hash_to_node: dict = {}       # hash_position -> node_name
        self.nodes: set = set()

    def _hash(self, key: str) -> int:
        """MD5 hash mapped to [0, 2^32)."""
        return int(hashlib.md5(key.encode()).hexdigest(), 16) % (2 ** 32)

    def add_node(self, node: str):
        """Add a physical node with virtual_nodes positions on the ring."""
        self.nodes.add(node)
        for i in range(self.virtual_nodes):
            vnode_key = f"{node}:vnode:{i}"
            position = self._hash(vnode_key)
            insort(self.ring, position)
            self.hash_to_node[position] = node

    def remove_node(self, node: str):
        """Remove a node and all its virtual positions."""
        self.nodes.discard(node)
        for i in range(self.virtual_nodes):
            vnode_key = f"{node}:vnode:{i}"
            position = self._hash(vnode_key)
            if position in self.hash_to_node:
                self.ring.remove(position)
                del self.hash_to_node[position]

    def get_node(self, key: str) -> str:
        """Find which node is responsible for a given key."""
        if not self.ring:
            raise Exception("No nodes in the ring")

        position = self._hash(key)
        # Find first node clockwise from position
        idx = bisect_right(self.ring, position)
        if idx == len(self.ring):
            idx = 0  # Wrap around the ring
        return self.hash_to_node[self.ring[idx]]

    def get_distribution(self) -> dict:
        """Show how many virtual nodes each physical node owns."""
        distribution = {node: 0 for node in self.nodes}
        for node in self.hash_to_node.values():
            distribution[node] += 1
        return distribution
